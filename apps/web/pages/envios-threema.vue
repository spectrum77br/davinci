<script setup lang="ts">
// Cadastros › Envios Threema (tarefa 16). Cada aviso que o DaVinci (e o Mac
// do escritório) manda pelo Threema, num lugar só: o que é, quando sai, quem
// recebe, do que depende, se está ligado e como foi o último envio.
//
// O código descreve cada envio (o catálogo); o banco vai decidir quem recebe.
// Enquanto um envio não foi migrado (todos, nesta fase), quem recebe é a
// configuração antiga de sempre — a faixa âmbar diz qual e onde ela é editada
// hoje. Nada desta tela muda quem recebe um aviso do servidor ainda não
// migrado. Os IDs do Threema nunca aparecem inteiros.
//
// Endereço: ?envio=<chave> abre a gaveta do envio (&regra=<id> marca a regra
// de status do item 1); ?pessoa=<id> mostra só os envios daquela pessoa;
// ?aba=grupos|contatos abre Grupos ou Contatos externos.
//
// Edição (C7, só admin): na gaveta, para o envio que lê o Cadastro (o do
// servidor migrado e o do Mac); Grupos e Contatos externos nas abas; e o
// botão de emergência, que volta TODOS os envios para a configuração antiga.
//
// M-558 (Harry 07/12/2026, pedido do dono; regra 18, a peça comum da M-550): em Grupos e Contatos
// externos, a barra é Ligar a emergência | + Incluir (branco; em Grupos abre o formulário do "Novo
// grupo", que saiu; em Contatos, a janela do cadastro) e, à direita, a barra da peça de seleção do
// painel da aba (Selecionar todos | Desativar, só em Contatos | lixeira | "7 grupos · 0
// selecionados" ×). Cada painel cria a sua seleção e a mostra aqui; trocar de sub-aba tira o
// painel e limpa a seleção. Só administrador (a dica de hoje). Envios não muda.
import { computed, onMounted, ref, watch } from 'vue'
import { MessageSquare, Plus, RefreshCw, Search, X } from 'lucide-vue-next'
import { TABS_THREEMA } from '~/lib/navGroups'
import type { AcaoLote, SelecaoLote } from '~/composables/useSelecaoLote'
import {
  FREQUENCIA, ONDE_RODA, SITUACAO, classeFaixa, porRegraTexto, quemRecebeTexto, roboDesligado, ultimoEnvioTexto,
  type Envio, type Lista,
} from '~/lib/enviosThreema'

definePageMeta({ middleware: ['admin'] })

const { api } = useApi()
const route = useRoute()
const router = useRouter()
const isAdmin = useIsAdmin()

const lista = ref<Lista | null>(null)
const carregando = ref(false)
const erro = ref<string | null>(null)

const busca = ref('')
const painel = ref('')
const ondeRoda = ref('')
const situacao = ref('')
const pessoa = computed(() => (typeof route.query.pessoa === 'string' ? route.query.pessoa : ''))

let seq = 0
async function carregar() {
  const meu = ++seq
  carregando.value = true
  erro.value = null
  try {
    const query: Record<string, string> = {}
    if (painel.value) query.painel = painel.value
    if (ondeRoda.value) query.onde_roda = ondeRoda.value
    if (situacao.value) query.situacao = situacao.value
    if (busca.value.trim()) query.busca = busca.value.trim()
    if (pessoa.value) query.pessoa = pessoa.value
    const r = await api<Lista>('/api/threema/envios', { query })
    if (meu !== seq) return
    lista.value = r
  } catch {
    if (meu !== seq) return
    erro.value = 'Não deu para carregar os envios do Threema. Tente atualizar.'
  } finally {
    if (meu === seq) carregando.value = false
  }
}

let espera: ReturnType<typeof setTimeout> | null = null
watch(busca, () => {
  if (espera) clearTimeout(espera)
  espera = setTimeout(carregar, 300)
})
watch([painel, ondeRoda, situacao, pessoa], () => carregar())
onMounted(carregar)

const temFiltro = computed(
  () => !!(busca.value.trim() || painel.value || ondeRoda.value || situacao.value || pessoa.value),
)
function limparFiltros() {
  busca.value = ''
  painel.value = ''
  ondeRoda.value = ''
  situacao.value = ''
  if (pessoa.value) tirarDoEndereco('pessoa')
}

function tirarDoEndereco(...chaves: string[]) {
  const query = { ...route.query }
  for (const k of chaves) delete query[k]
  router.replace({ query })
}

// Os envios por painel, na ordem do catálogo.
const porPainel = computed(() => {
  const grupos: { painel: string; envios: Envio[] }[] = []
  for (const e of lista.value?.envios ?? []) {
    let g = grupos.find((x) => x.painel === e.painel)
    if (!g) {
      g = { painel: e.painel, envios: [] }
      grupos.push(g)
    }
    g.envios.push(e)
  }
  return grupos
})

// Abas da página: Envios | Grupos | Contatos externos (no endereço, ?aba=).
const ABAS = [['envios', 'Envios'], ['grupos', 'Grupos'], ['contatos', 'Contatos externos']] as const
type Aba = (typeof ABAS)[number][0]
const aba = computed<Aba>(() =>
  route.query.aba === 'grupos' || route.query.aba === 'contatos' ? route.query.aba : 'envios',
)
function trocarAba(a: Aba) {
  const query = { ...route.query }
  if (a === 'envios') delete query.aba
  else query.aba = a
  delete query.envio
  delete query.regra
  router.replace({ query })
}

// Emergência: um clique volta todos os envios para a configuração antiga
// (vale no próximo envio, sem recriar container).
const mudandoEmergencia = ref(false)
async function alternarEmergencia() {
  const atual = lista.value?.emergencia
  if (!atual || mudandoEmergencia.value) return
  const ligar = !atual.usar_legado
  const pergunta = ligar
    ? 'Ligar a emergência? TODOS os envios voltam para a configuração antiga no próximo envio '
      + '(o Cadastro deixa de valer até desligar).'
    : 'Desligar a emergência? Os envios migrados voltam a ler a lista daqui.'
  if (!confirm(pergunta)) return
  mudandoEmergencia.value = true
  erro.value = null
  try {
    await api('/api/threema/emergencia', { method: 'POST', body: { usar_legado: ligar } })
    await carregar()
  } catch (e: any) {
    erro.value = e?.data?.detail?.message || 'Não deu para mudar a emergência.'
  } finally {
    mudandoEmergencia.value = false
  }
}
// M-416 (03/12/2026): a caixa da emergência saiu do alto; o texto dela é a dica do botão. Ligada
// (aqui ou pelo servidor), o botão fica cheio na cor do tema: antes só a caixa avisava.
const emergenciaLigada = computed(() => !!(lista.value?.emergencia.usar_legado || lista.value?.emergencia.env_desligado))
const dicaEmergencia = computed(() => {
  const e = lista.value?.emergencia
  const situacao = e?.usar_legado
    ? `LIGADA${e.alterado_por ? ` por ${e.alterado_por}` : ''}: todos os envios usam a configuração antiga.`
    : e?.env_desligado
      ? 'Ligada pelo servidor (só o técnico desliga): todos usam a configuração antiga. THREEMA_CADASTRO_ATIVO=false no servidor.'
      : 'Desligada. Os envios migrados leem a lista daqui.'
  return `Emergência: voltar todos para a configuração antiga. ${situacao}`
})
// M-416: o "Novo grupo" da aba Grupos fica na barra; quem abre o formulário é o painel dela.
// M-558: o "+ Incluir" (Grupos: o formulário do grupo; Contatos: a janela do cadastro) e a barra
// da peça de seleção do painel da aba.
const grupos = ref<{ novo: () => void; selecao: SelecaoLote } | null>(null)
const contatos = ref<{
  incluir: () => void
  selecao: SelecaoLote
  avisos: (acao: AcaoLote<any> | null | undefined, itens: any[]) => string[]
} | null>(null)
const selecaoDaAba = computed<SelecaoLote | null>(() =>
  (aba.value === 'grupos' ? grupos.value?.selecao : aba.value === 'contatos' ? contatos.value?.selecao : null) ?? null,
)
function incluir() {
  if (aba.value === 'grupos') grupos.value?.novo()
  else if (aba.value === 'contatos') contatos.value?.incluir()
}
// Os avisos da janela (o Desativar de Contatos: "<nome> está em N lista(s): vai parar…").
function avisosDaJanela(acao: AcaoLote<any> | null | undefined, itens: any[]): string[] {
  return aba.value === 'contatos' ? contatos.value?.avisos(acao, itens) ?? [] : []
}
const contagem = computed(() => lista.value?.contagem ?? ({} as Record<string, number>))

// Descrição longa: "ver mais" por linha.
const abertas = ref<Set<string>>(new Set())
function alternarDescricao(chave: string) {
  const s = new Set(abertas.value)
  if (s.has(chave)) s.delete(chave)
  else s.add(chave)
  abertas.value = s
}

// Gaveta do envio: pelo endereço (?envio=), para o link direto abrir nela.
const envioAberto = computed(() => (typeof route.query.envio === 'string' ? route.query.envio : null))
const regraMarcada = computed(() => (typeof route.query.regra === 'string' ? route.query.regra : null))
function abrir(e: Envio) {
  router.replace({ query: { ...route.query, envio: e.chave } })
}
function fechar() {
  tirarDoEndereco('envio', 'regra')
}
</script>

<template>
  <div>
    <!-- A gaveta fica FORA do space-y-4: senão ganha o margin-top de 16 px e o
         topo da tela fica sem escurecer. -->
    <div class="space-y-4">
      <!-- M-416 (03/12/2026): o topo de Cadastros (components/CadastrosTopo.vue): "Cadastros", a 1ª
           fileira, Envios | Grupos | Contatos externos e a barra numa linha. Saíram o título
           Threema, a frase, as contagens e a caixa da emergência (virou botão da barra). -->
      <CadastrosTopo>
        <!-- M-968 (16/12/2026): Threema | Envios (todos os envios, só para quem está na lista do Histórico). -->
        <RouteTabs :tabs="TABS_THREEMA" sub />
        <!-- M-241 (02/12/2026): as seções no padrão das abas do tema (globals.css: .abas-padrao,
             .aba-padrao e .aba-ativa): botões de 34px, a ativa na cor do tema; sem o sublinhado. -->
        <nav class="abas-padrao" aria-label="Seções do Threema">
          <button
            v-for="[k, rotulo] in ABAS"
            :key="k"
            type="button"
            class="aba-padrao"
            :class="{ 'aba-ativa': aba === k }"
            :aria-current="aba === k ? 'page' : undefined"
            @click="trocarAba(k)"
          >{{ rotulo }}</button>
        </nav>
        <!-- M-558: a barra sempre (Grupos e Contatos têm o "+ Incluir" e a seleção). -->
        <template #barra>
          <template v-if="aba === 'envios'">
            <div class="relative flex-1 min-w-[200px] max-w-sm" data-campo-busca>
              <Search class="pointer-events-none absolute left-2 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-muted-foreground" />
              <input
                v-model="busca"
                class="h-7 w-full rounded border border-input bg-background pl-7 pr-2 py-0 text-sm"
                placeholder="envio, pessoa, remetente..."
              />
            </div>
            <select v-model="painel" class="h-7 rounded border border-input bg-background px-2 py-0 text-xs" title="Painel">
              <option value="">Painel: todos</option>
              <option v-for="p in lista?.paineis ?? []" :key="p" :value="p">{{ p }}</option>
            </select>
            <select v-model="ondeRoda" class="h-7 rounded border border-input bg-background px-2 py-0 text-xs" title="Onde roda">
              <option value="">Onde roda: todos</option>
              <option v-for="(rotulo, k) in ONDE_RODA" :key="k" :value="k">{{ rotulo }}</option>
            </select>
            <select v-model="situacao" class="h-7 rounded border border-input bg-background px-2 py-0 text-xs" title="Situação">
              <option value="">Situação: todas</option>
              <option v-for="(s, k) in SITUACAO" :key="k" :value="k">
                {{ s.rotulo }} ({{ contagem[k] ?? 0 }})
              </option>
            </select>
            <span v-if="pessoa" class="inline-flex items-center gap-1 rounded-full border px-2 py-1 text-xs" data-filtro-pessoa>
              Só os envios de {{ lista?.pessoa?.nome || 'uma pessoa' }}
              <span class="text-muted-foreground">(fora os do Mac, que ainda usam a lista de lá)</span>
              <button type="button" aria-label="tirar o filtro da pessoa" @click="tirarDoEndereco('pessoa')">
                <X class="size-3" />
              </button>
            </span>
            <button v-if="temFiltro" type="button" class="text-xs text-muted-foreground underline" @click="limparFiltros">
              limpar filtros
            </button>
          </template>
          <button
            v-if="lista"
            type="button"
            class="btn btn-sm h-7 py-0"
            :class="{ 'btn-primary': emergenciaLigada }"
            :title="dicaEmergencia"
            :disabled="mudandoEmergencia"
            data-acao="emergencia"
            @click="alternarEmergencia"
          >{{ lista.emergencia.usar_legado ? 'Desligar a emergência' : 'Ligar a emergência' }}</button>
          <button
            v-if="aba === 'envios'"
            type="button"
            class="btn btn-sm btn-primary h-7 py-0"
            :disabled="carregando"
            data-acao="atualizar"
            @click="carregar"
          >
            <RefreshCw class="size-4 mr-1" :class="{ 'animate-spin': carregando }" /> Atualizar
          </button>
          <!-- M-558: + Incluir branco (saiu o "Novo grupo"); depois, à direita, a peça de seleção. -->
          <button
            v-if="aba !== 'envios'"
            type="button"
            class="btn btn-sm h-7 py-0"
            :disabled="!isAdmin"
            :title="isAdmin ? undefined : 'Só administrador'"
            data-acao="incluir"
            @click="incluir"
          >
            <Plus class="size-4 mr-1" /> Incluir
          </button>
          <SelecaoLoteBarra v-if="selecaoDaAba" :key="aba" :selecao="selecaoDaAba">
            <template #janela="{ acao, itens }">
              <ul
                v-if="avisosDaJanela(acao, itens).length"
                class="max-h-48 overflow-y-auto list-disc pl-4 text-xs space-y-0.5 text-amber-700 dark:text-amber-400"
                data-avisos-janela
              >
                <li v-for="(l, i) in avisosDaJanela(acao, itens)" :key="i">{{ l }}</li>
              </ul>
            </template>
          </SelecaoLoteBarra>
        </template>
      </CadastrosTopo>

      <div v-if="erro" class="rounded-md border border-red-300 bg-red-50 px-3 py-2 text-sm text-red-700 dark:bg-red-950/30 dark:text-red-300">{{ erro }}</div>

      <EnviosThreemaGrupos v-if="aba === 'grupos'" ref="grupos" @mudou="carregar" />
      <EnviosThreemaContatos v-else-if="aba === 'contatos'" ref="contatos" @mudou="carregar" />
      <template v-else>
        <p v-if="carregando && !lista" class="rounded-md border py-10 text-center text-sm text-muted-foreground" data-carregando>
          Carregando envios…
        </p>

        <div v-if="lista && !lista.envios.length" class="rounded-md border py-10 text-center text-sm text-muted-foreground">
          <MessageSquare class="mx-auto mb-2 size-6 opacity-50" />
          Nenhum envio com esses filtros.
        </div>

        <!-- M-416 (03/12/2026): o nome do bloco 13px/600 cinza, 13px abaixo do bloco de cima e 6px
             acima da moldura. Sem altura máxima: a página rola. -->
        <div v-if="porPainel.length" class="space-y-[13px]">
        <section v-for="g in porPainel" :key="g.painel">
          <h2 class="mb-1.5 text-[13px] font-semibold text-muted-foreground">{{ g.painel }}</h2>
          <!-- M-241 (02/12/2026): sai a .table-card (a moldura fica: uma só, 0,75px, raio 4px) e a
               tabela vai para o padrão do tema (.tabela-padrao, globals.css): cabeçalho e linha com
               o mouse na cor do tema (a coluna Ações, fixa, também, e segue opaca, sem o traço do
               lado), células brancas 12px/400 pretas (a 2ª linha também), tudo no centro e só o
               Envio à esquerda. Recuos de antes (12px × 10px). A linha não gerenciada segue cinza. -->
          <div class="rounded border-[0.75px] overflow-x-auto">
            <table class="tabela-padrao w-full text-sm">
              <thead>
                <tr>
                  <th class="px-3 py-2.5 min-w-[18rem]">Envio</th>
                  <th class="px-3 py-2.5">Frequência</th>
                  <th class="px-3 py-2.5 min-w-[12rem]">Quem recebe</th>
                  <th class="px-3 py-2.5">Depende de</th>
                  <th class="px-3 py-2.5">Ativo</th>
                  <th class="px-3 py-2.5 whitespace-nowrap">Último envio</th>
                  <th class="coluna-acoes px-3 py-2.5">Ações</th>
                </tr>
              </thead>
              <tbody>
                <tr
                  v-for="e in g.envios"
                  :key="e.chave"
                  :data-envio="e.chave"
                  class="align-top"
                  :class="{ 'text-muted-foreground bg-muted/20': !e.gerenciado }"
                >
                  <td class="px-3 py-2.5">
                    <button type="button" class="text-left hover:underline" data-abrir-nome @click="abrir(e)">
                      {{ e.nome }}<span v-if="e.aba" class="font-normal text-muted-foreground"> · {{ e.aba }}</span>
                    </button>
                    <div>
                      <span :class="abertas.has(e.chave) ? '' : 'line-clamp-2'">{{ e.descricao }}</span>
                      <button
                        v-if="e.descricao.length > 140"
                        type="button"
                        class="underline"
                        @click="alternarDescricao(e.chave)"
                      >{{ abertas.has(e.chave) ? 'ver menos' : 'ver mais' }}</button>
                    </div>
                    <div v-if="e.ultimo?.titulo" class="mt-0.5">
                      última mensagem: {{ e.ultimo.titulo }}
                    </div>
                    <ul v-if="e.faixas.length" class="mt-1 space-y-1">
                      <li
                        v-for="(f, i) in e.faixas"
                        :key="i"
                        class="rounded border px-2 py-1 text-xs"
                        :class="classeFaixa(f.tipo)"
                        :data-faixa="f.situacao"
                      >{{ f.texto }}</li>
                    </ul>
                  </td>
                  <td class="px-3 py-2.5 whitespace-nowrap">
                    <span class="pill-muted">{{ FREQUENCIA[e.frequencia_tipo] }}</span>
                    <div class="mx-auto mt-0.5 whitespace-normal max-w-[12rem]">{{ e.frequencia_texto }}</div>
                    <div>{{ ONDE_RODA[e.onde_roda] }}</div>
                  </td>
                  <td class="px-3 py-2.5">
                    <span
                      v-if="e.gerenciado && !e.quem_recebe.nomes.length"
                      class="text-xs"
                      :class="e.onde_roda === 'mac' || roboDesligado(e) ? 'text-muted-foreground' : 'text-red-700 font-medium dark:text-red-400'"
                    >{{ e.onde_roda === 'mac' ? 'a lista do próprio Mac' : roboDesligado(e) ? 'ninguém (robô desligado)' : 'ninguém' }}</span>
                    <span v-else>{{ e.quem_recebe.por_regra?.regras ? `padrão: ${quemRecebeTexto(e)}` : quemRecebeTexto(e) }}</span>
                    <div v-if="porRegraTexto(e)" data-por-regra>{{ porRegraTexto(e) }}</div>
                  </td>
                  <td class="px-3 py-2.5">
                    <ul v-if="e.depende_de.length" class="space-y-0.5">
                      <li v-for="d in e.depende_de" :key="d.alvo" :class="d.ok ? 'text-muted-foreground' : 'text-amber-700 dark:text-amber-400'">
                        <template v-if="d.ok">✓ {{ d.texto }}</template>
                        <template v-else>! Precisa: {{ d.texto }} — hoje: {{ d.estado }}</template>
                      </li>
                    </ul>
                    <span v-else class="text-muted-foreground">—</span>
                  </td>
                  <td class="px-3 py-2.5">
                    <span :class="e.ativo ? '' : 'text-muted-foreground'">{{ e.ativo_texto }}</span>
                  </td>
                  <td class="px-3 py-2.5 min-w-[7rem] max-w-[12rem]">
                    <span
                      :class="e.ultimo && (e.ultimo.falhas || !e.ultimo.total) ? 'text-red-700 dark:text-red-400' : ''"
                    >{{ ultimoEnvioTexto(e.ultimo, undefined, e) }}</span>
                  </td>
                  <td class="coluna-acoes px-3 py-2.5 whitespace-nowrap">
                    <button
                      type="button"
                      class="h-8 rounded-md border px-2 text-xs hover:bg-muted"
                      @click="abrir(e)"
                    >{{ e.editavel ? 'Editar' : 'Detalhes' }}</button>
                  </td>
                </tr>
              </tbody>
            </table>
          </div>
        </section>
        </div>
      </template>

    </div>

    <EnviosThreemaGaveta
      :chave="envioAberto"
      :regra="regraMarcada"
      @fechar="fechar"
      @mudou="carregar"
    />
  </div>
</template>

<style scoped>
/* A coluna Ações fica presa à direita: na tabela larga (e no celular) o
   botão continua à vista sem arrastar o cartão para o lado. Fundo opaco para
   cobrir o que rola por baixo.
   M-241 (02/12/2026): o fundo é COR (não mais imagem), para a linha com o mouse
   da .tabela-padrao pintar a célula fixa também; saiu o traço do lado (sem
   linha vertical). No cabeçalho, a cor do cabeçalho do tema — só na tela: no papel
   impresso o cabeçalho inteiro sai branco (regra de impressão da .tabela-padrao), e
   esta regra, mais forte, deixaria a célula "Ações" cinza (M-241, 02/12/2026). */
.coluna-acoes {
  position: sticky;
  right: 0;
  z-index: 1;
  background-color: hsl(var(--card));
}
@media screen {
  thead .coluna-acoes {
    background-color: hsl(var(--tema-cabecalho));
  }
}
</style>
