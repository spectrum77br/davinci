<script setup lang="ts">
// App Uranyx › Smart Cooking (09/12/2026): as receitas que a máquina Smart
// Cooking JS6008 busca no servidor IoT próprio (iot.uranyx.com.br), copiadas
// do fornecedor para o banco da API do app. Aqui: o resumo (receitas por
// idioma, última sincronização, rotas que o nosso servidor já responde,
// máquinas vistas nos últimos 7 dias), a lista por idioma, a gaveta que edita
// os textos, o "Traduzir para pt-BR", as categorias e o "Sincronizar com o
// fornecedor" (vai para a fila do worker; a tela acompanha pelo histórico).
// Rotas /admin/maquina/* da API do app (contrato do Smart Cooking, seção 5).
// A aba Receitas é OUTRA coisa: as receitas do Descobrir do app.
// Contrato 2 (receitas nossas): "Nova receita" (em branco ou duplicando), a
// situação de cada linha (Rascunho/Oculta, Em teste, Publicada), os selos
// "Nossa" e "Foto nossa", as máquinas de teste e os avisos de quando a
// receita nossa ainda não chega à máquina. A receita nossa abre no editor
// (/app-uranyx/maquina-receita/<id>); a do fornecedor, na gaveta.
import { ChefHat, ImageOff, ListOrdered, Plus, RefreshCw, Search } from 'lucide-vue-next'
import { Button } from '~/components/ui/button'
import { useAppUranyx } from '~/composables/useAppUranyx'
import {
  avisosSincronizacao, carregarCategoriasMaquina, categoriasDaReceitaMaquina, DIFICULDADE_MAQUINA_LABEL,
  emCategoriaInativaMaquina, erroAppUranyx, filtrarReceitasMaquina, IDIOMA_MAQUINA_LABEL, IDIOMA_MAQUINA_PADRAO,
  IDIOMAS_MAQUINA, idiomasReceitaLocal, linhasDoErro, linhasResumoSincronizacao, naMaquina, normalizarResumoMaquina,
  receitaNossa, rotaEditorReceitaMaquina, rotulo, rotuloSituacaoLinhaMaquina, seloSincronizacao,
  SITUACAO_RECEITA_MAQUINA_LABEL, situacaoDaLinhaMaquina, TABS_APP_URANYX, urlArquivoMaquina,
  type AlvoReceitaMaquina, type CategoriaMaquina, type IdiomaMaquina, type ReceitaLocalMaquina, type ReceitaMaquina,
  type ReceitaMaquinaResumo, type ResumoMaquina, type SincronizacaoMaquina, type SituacaoReceitaMaquina,
} from '~/lib/appUranyx'

definePageMeta({ middleware: ['admin', 'app-uranyx'] })

const { chamar, indisponivel } = useAppUranyx()
const toasts = useToasts()
const router = useRouter()

// ─── resumo ─────────────────────────────────────────────────────────────────
const resumo = ref<ResumoMaquina | null>(null)
const carregandoResumo = ref(false)
const erroResumo = ref<string | null>(null)

// ─── lista (um idioma por vez) ──────────────────────────────────────────────
const idioma = ref<IdiomaMaquina>(IDIOMA_MAQUINA_PADRAO)
// De que idioma são as receitas e categorias na tela (troca só quando chegam).
const idiomaDaLista = ref<string | null>(null)
// As categorias como a máquina as vê no idioma: em pt-BR, as que ainda não têm
// nome pt-BR vêm do pt-PT (recuo).
const categorias = ref<CategoriaMaquina[]>([])
const receitas = ref<ReceitaMaquinaResumo[]>([])
const carregando = ref(false)
const erro = ref<string | null>(null)

// Os filtros (fora o idioma) rodam aqui, sobre a lista do idioma: a busca
// ignora acento ("maca" acha "Maçã").
const categoria = ref('')
const busca = ref('')
const situacao = ref<'' | SituacaoReceitaMaquina>('')

// ─── sincronizar com o fornecedor ───────────────────────────────────────────
// O POST põe a cópia na fila (202 `{id}`); a tela lê o histórico a cada 3 s
// até ela terminar (no máximo 15 min; depois disso ela segue no servidor).
const INTERVALO_SYNC_MS = 3000
const MAX_CONSULTAS_SYNC = 300
const sincronizando = ref(false)
const acompanhando = ref(false)
const erroSync = ref<string | null>(null)
const historico = ref<SincronizacaoMaquina[]>([])
const carregandoHistorico = ref(false)
const erroHistorico = ref<string | null>(null)
const historicoAberto = ref(false)
let idAcompanhado: string | null = null
let consultas = 0
let timer: ReturnType<typeof setTimeout> | null = null
let desmontada = false
// Sincronização que a tela já viu terminar: o resumo atrasado não a faz
// acompanhar de novo.
const terminadas = new Set<string>()

let seqResumo = 0
async function carregarResumo() {
  const meu = ++seqResumo
  carregandoResumo.value = true
  erroResumo.value = null
  try {
    const r = normalizarResumoMaquina(await chamar('maquina/resumo'))
    if (meu !== seqResumo) return
    resumo.value = r
    // Sincronização que já estava rodando (outra pessoa, ou a tela recarregada): acompanha.
    const ult = r.ultima_sincronizacao
    if (ult && seloSincronizacao(ult) === 'andamento' && !acompanhando.value && !terminadas.has(String(ult.id))) {
      acompanhar(ult.id)
    }
  } catch (e: any) {
    if (meu !== seqResumo) return
    erroResumo.value = erroAppUranyx(e, 'Não deu para carregar o resumo').texto
  } finally {
    if (meu === seqResumo) carregandoResumo.value = false
  }
}

let seqLista = 0
async function carregarLista() {
  const meu = ++seqLista
  const qual = idioma.value
  carregando.value = true
  erro.value = null
  // Outro idioma: a lista do anterior sai já (carregando, ou se o pedido
  // falhar, a tela não mostra receitas de um idioma com o seletor em outro).
  if (idiomaDaLista.value !== qual) {
    receitas.value = []
    categorias.value = []
    idiomaDaLista.value = null
  }
  try {
    const [c, r] = await Promise.all([
      carregarCategoriasMaquina(chamar, qual, resumo.value?.idiomas_recuo),
      chamar<ReceitaMaquinaResumo[]>('maquina/receitas', { query: { idioma: qual } }),
    ])
    if (meu !== seqLista) return
    categorias.value = c
    receitas.value = r
    idiomaDaLista.value = qual
    // A categoria escolhida pode não existir no outro idioma.
    if (categoria.value && !c.some((x) => String(x.id) === categoria.value)) categoria.value = ''
  } catch (e: any) {
    if (meu !== seqLista) return
    erro.value = erroAppUranyx(e, 'Não deu para carregar as receitas da máquina').texto
  } finally {
    if (meu === seqLista) carregando.value = false
  }
}

function carregar() {
  return Promise.all([carregarResumo(), carregarLista()])
}

watch(idioma, () => {
  void carregarLista()
})

const filtradas = computed(() => filtrarReceitasMaquina(receitas.value, {
  categoria: categoria.value, busca: busca.value, situacao: situacao.value,
}))

const categoriasOrdenadas = computed(() => [...categorias.value].sort((a, b) => a.ordem - b.ordem || a.nome.localeCompare(b.nome, 'pt-BR')))

const temFiltro = computed(() => !!(busca.value.trim() || categoria.value || situacao.value))
function limparFiltros() {
  busca.value = ''
  categoria.value = ''
  situacao.value = ''
}

// "Ocultas" como a API do app conta: fora da máquina (oculta ou sumiu do fornecedor).
const contagem = computed(() => ({
  total: receitas.value.length,
  ocultas: receitas.value.filter((r) => !naMaquina(r)).length,
  editadas: receitas.value.filter((r) => r.editada).length,
  mudaram: receitas.value.filter((r) => r.mudou_no_fornecedor).length,
}))
const emTeste = computed(() => receitas.value.filter((r) => situacaoDaLinhaMaquina(r) === 'teste' && !r.sumiu).length)

// Contrato 2: a máquina em pt-PT recebe a versão pt-BR, quando há
// (IOT_IDIOMAS_PREFERENCIA); a aba pt-PT avisa quantas.
const avisoPreferenciaPt = computed(() => {
  const r = resumo.value
  if (idioma.value !== 'pt-PT' || !r || !(r.idiomas_preferencia['pt-PT'] ?? []).includes('pt-BR')) return null
  const br = r.idiomas.find((i) => i.idioma === 'pt-BR')
  const n = (br?.publicadas ?? 0) + (br?.em_teste ?? 0)
  if (!n) return null
  return `${n} ${n === 1 ? 'receita em pt-BR chega' : 'receitas em pt-BR chegam'} às máquinas em português (preferência pt-PT → pt-BR).`
})

// A API do app do contrato 2 diz se as rotas que levam receita nossa à máquina
// estão ligadas; a de antes não manda (aí a faixa não aparece: nada se cria).
// A API do app já tem as rotas das receitas nossas (manda os idiomas em que se cria).
const contrato2 = computed(() => !!resumo.value?.idiomas_receita_local.length)
const rotasDesligadas = computed(() => !!resumo.value && resumo.value.idiomas_receita_local.length > 0 && !resumo.value.rotas_receitas_locais)

// As outras categorias em que a máquina mostra a receita (além da principal).
function outrasCategorias(r: ReceitaMaquinaResumo): string[] {
  return categoriasDaReceitaMaquina(r)
    .filter((id) => id !== r.categoria_id)
    .map((id) => categorias.value.find((c) => c.id === id)?.nome ?? `nº ${id}`)
}

function categoriaInativa(r: ReceitaMaquinaResumo): boolean {
  return emCategoriaInativaMaquina(r, categorias.value)
}

// Quantas receitas cada idioma tem (do resumo), para o <select>.
function rotuloIdioma(i: string): string {
  const n = resumo.value?.idiomas.find((x) => x.idioma === i)?.receitas
  return `${i} · ${IDIOMA_MAQUINA_LABEL[i] ?? i}${n == null ? '' : ` (${n})`}`
}

// Miniatura que não abriu (imagem que ainda não foi espelhada): o ícone no lugar.
const imagensQuebradas = reactive(new Set<string>())
function chave(r: Pick<ReceitaMaquinaResumo, 'id' | 'idioma'>): string {
  return `${r.id}:${r.idioma}`
}

// ─── sincronizar ────────────────────────────────────────────────────────────
function parar() {
  if (timer) clearTimeout(timer)
  timer = null
}

// `id` null: acompanha a mais recente do histórico.
function acompanhar(id: number | string | null) {
  parar()
  idAcompanhado = id == null ? null : String(id)
  consultas = 0
  erroSync.value = null
  acompanhando.value = true
  void consultarSincronizacao()
}

// Um passo do acompanhamento: lê o histórico; terminou → aviso e recarrega a
// tela; senão, agenda o próximo.
async function consultarSincronizacao() {
  timer = null
  if (!acompanhando.value || desmontada) return
  consultas++
  let lista: SincronizacaoMaquina[]
  try {
    lista = await chamar<SincronizacaoMaquina[]>('maquina/sincronizacoes')
  } catch (e: any) {
    acompanhando.value = false
    erroSync.value = erroAppUranyx(e, 'Não deu para acompanhar a sincronização').texto
    return
  }
  if (desmontada || !acompanhando.value) return
  historico.value = Array.isArray(lista) ? lista : []
  const s = idAcompanhado ? historico.value.find((x) => String(x.id) === idAcompanhado) : historico.value[0]
  if (s && seloSincronizacao(s) !== 'andamento') {
    acompanhando.value = false
    terminadas.add(String(s.id))
    const selo = seloSincronizacao(s)
    if (selo === 'ok') {
      const linhas = linhasResumoSincronizacao(s.resumo)
      toasts.success('Sincronização com o fornecedor concluída', linhas.length ? linhas : 'As receitas da máquina estão em dia.')
    } else if (selo === 'parcial') {
      // Terminou, mas parte ficou como estava (um idioma, imagens…): os avisos dizem o quê.
      const avisos = avisosSincronizacao(s.resumo)
      toasts.warning('Sincronização terminou em parte', avisos.length ? avisos : 'Veja o histórico.')
    } else {
      toasts.error('A sincronização com o fornecedor falhou', s.erro || 'Veja o histórico.')
    }
    await carregar()
    return
  }
  if (consultas >= MAX_CONSULTAS_SYNC) {
    acompanhando.value = false
    erroSync.value = 'A sincronização ainda não terminou: ela segue no servidor. Use "atualizar" mais tarde.'
    return
  }
  timer = setTimeout(() => {
    void consultarSincronizacao()
  }, INTERVALO_SYNC_MS)
}

async function sincronizar() {
  if (sincronizando.value || acompanhando.value) return
  sincronizando.value = true
  erroSync.value = null
  try {
    const r = await chamar<{ id?: number | string } | null>('maquina/sincronizar', { method: 'POST' })
    toasts.info('Sincronização na fila', 'A cópia do fornecedor roda no servidor; esta tela acompanha até terminar.')
    acompanhar(r?.id ?? null)
  } catch (e: any) {
    const er = erroAppUranyx(e, 'Não deu para sincronizar')
    if (er.status === 409) {
      // Já tem uma rodando: acompanha ela.
      toasts.info('Já há uma sincronização rodando', er.texto)
      acompanhar(null)
    } else {
      toasts.error('Não deu para sincronizar', [er.texto, ...linhasDoErro(er)])
    }
  } finally {
    sincronizando.value = false
  }
}

// O que o cartão do resumo mostra: a que está sendo acompanhada (como o
// histórico a vê agora) ou a última do resumo.
const sincronizacaoNaTela = computed<SincronizacaoMaquina | null>(() => {
  const ult = resumo.value?.ultima_sincronizacao ?? null
  if (!acompanhando.value) return ult
  const s = idAcompanhado ? historico.value.find((x) => String(x.id) === idAcompanhado) : historico.value[0]
  return s ?? (ult && String(ult.id) === idAcompanhado ? ult : null)
})

async function abrirHistorico() {
  historicoAberto.value = true
  // O erro de uma abertura anterior não fica em cima da lista viva do acompanhamento.
  erroHistorico.value = null
  if (acompanhando.value) return
  carregandoHistorico.value = true
  try {
    historico.value = await chamar<SincronizacaoMaquina[]>('maquina/sincronizacoes')
  } catch (e: any) {
    erroHistorico.value = erroAppUranyx(e, 'Não deu para carregar o histórico').texto
  } finally {
    carregandoHistorico.value = false
  }
}

// ─── gavetas ────────────────────────────────────────────────────────────────
const gavetaAberta = ref(false)
const alvo = ref<AlvoReceitaMaquina | null>(null)
const categoriasAbertas = ref(false)

function abrir(r: Pick<ReceitaMaquinaResumo, 'id' | 'idioma' | 'editavel' | 'origem'>, outroIdioma?: string) {
  const qual = outroIdioma ?? r.idioma
  // A receita nossa abre no editor (todas as versões dela são nossas).
  if (receitaNossa(r)) {
    void router.push(rotaEditorReceitaMaquina(r.id, qual))
    return
  }
  alvo.value = { id: r.id, idioma: qual }
  gavetaAberta.value = true
}

function editar(a: AlvoReceitaMaquina) {
  gavetaAberta.value = false
  void router.push(rotaEditorReceitaMaquina(a.id, a.idioma))
}

// ─── nova receita ───────────────────────────────────────────────────────────
const novaAberta = ref(false)
const origemNova = ref<(AlvoReceitaMaquina & { nome?: string; origem?: string | null }) | null>(null)
const idiomasNova = computed(() => idiomasReceitaLocal(resumo.value))

// Só com a API do app do contrato 2 (a de antes não tem POST maquina/receitas):
// o botão nem aparece, como o cartão das máquinas de teste.
function novaReceita() {
  if (!contrato2.value) return
  origemNova.value = null
  novaAberta.value = true
}

// "Duplicar como receita nossa" na gaveta da do fornecedor.
function duplicar(r: ReceitaMaquina) {
  gavetaAberta.value = false
  origemNova.value = { id: r.id, idioma: r.idioma, nome: r.nome, origem: r.origem }
  novaAberta.value = true
}

function aoCriar(r: ReceitaLocalMaquina) {
  void router.push(rotaEditorReceitaMaquina(r.id, r.idioma))
}

// A gaveta trocou de versão (outro idioma, ou a cópia pt-BR recém-criada).
function aoAbrir(a: AlvoReceitaMaquina) {
  alvo.value = a
  gavetaAberta.value = true
}

function aoSalvar(r: ReceitaMaquina) {
  const i = receitas.value.findIndex((x) => x.id === r.id && x.idioma === r.idioma)
  if (i >= 0) {
    const antes = receitas.value[i]
    receitas.value.splice(i, 1, {
      ...antes,
      nome: r.nome ?? antes.nome,
      categoria_id: r.categoria_id ?? antes.categoria_id,
      categoria_nome: r.categoria_nome ?? categorias.value.find((c) => c.id === r.categoria_id)?.nome ?? antes.categoria_nome,
      categorias: r.categorias ?? antes.categorias,
      dificuldade: r.dificuldade ?? antes.dificuldade,
      imagem: r.imagem ?? antes.imagem,
      publicada: r.publicada ?? antes.publicada,
      editada: r.editada ?? true,
      idiomas: r.idiomas ?? antes.idiomas,
      atualizado_em: r.atualizado_em ?? antes.atualizado_em,
      sumiu: r.sumiu ?? antes.sumiu,
      mudou_no_fornecedor: r.mudou_no_fornecedor ?? antes.mudou_no_fornecedor,
      versao: r.versao ?? antes.versao,
      // Contrato 2: a situação (mudada na gaveta), a revisão e a foto nossa.
      situacao: r.situacao ?? antes.situacao,
      editavel: r.editavel ?? antes.editavel,
      revisao: r.revisao ?? antes.revisao,
      foto_trocada: r.foto_trocada ?? antes.foto_trocada,
    })
  }
  void carregarResumo()
}

// Tradução criada ou apagada: muda a lista de idiomas das versões e as contas do resumo.
function aoMudarVersoes() {
  void carregar()
}

onBeforeUnmount(() => {
  desmontada = true
  parar()
})

// No fim: o onMounted dos testes roda na hora.
onMounted(() => {
  void carregar()
})
</script>

<template>
  <div class="space-y-4">
    <!-- M-241 (02/12/2026): `legado` = as abas no desenho de antes (o padrão do tema não é desta tela). -->
    <RouteTabs :tabs="TABS_APP_URANYX" legado />
    <PageHeader
      title="Smart Cooking"
      description="As receitas que a máquina Smart Cooking (JS6008) mostra, copiadas do fornecedor. Aqui se editam os textos, se traduz para pt-BR e se escolhe o que aparece; os parâmetros de cozimento não se editam."
    >
      <template #actions>
        <Button size="sm" variant="ghost" :disabled="carregando" @click="carregar()">
          <RefreshCw class="mr-1 size-4" :class="{ 'animate-spin': carregando }" /> atualizar
        </Button>
        <Button size="sm" variant="outline" :disabled="!!indisponivel" @click="categoriasAbertas = true">
          <ListOrdered class="mr-1 size-4" /> Categorias
        </Button>
        <Button v-if="contrato2" size="sm" variant="outline" :disabled="!!indisponivel" @click="novaReceita">
          <Plus class="mr-1 size-4" /> Nova receita
        </Button>
        <Button size="sm" :disabled="sincronizando || acompanhando || !!indisponivel" @click="sincronizar">
          <RefreshCw class="mr-1 size-4" :class="{ 'animate-spin': sincronizando || acompanhando }" />
          {{ sincronizando || acompanhando ? 'Sincronizando…' : 'Sincronizar com o fornecedor' }}
        </Button>
      </template>
    </PageHeader>

    <AppUranyxIndisponivel v-if="indisponivel" :mensagem="indisponivel" :carregando="carregando" @tentar="carregar()" />

    <template v-else>
      <AppUranyxMaquinaResumo
        :resumo="resumo"
        :carregando="carregandoResumo"
        :erro="erroResumo"
        :sincronizacao="sincronizacaoNaTela"
        :acompanhando="acompanhando"
        :erro-sync="erroSync"
        @historico="abrirHistorico"
      />

      <p
        v-if="rotasDesligadas"
        class="rounded-md border border-amber-300 bg-amber-50 px-3 py-2 text-sm text-amber-900 dark:border-amber-900 dark:bg-amber-950/40 dark:text-amber-200"
      >
        As máquinas ainda recebem as receitas do fornecedor: nada do que se cria aqui chega a elas até ligar as rotas (passo 2).
      </p>

      <AppUranyxMaquinasTeste v-if="contrato2" @mudou="carregarResumo" />

      <div class="flex flex-wrap items-center gap-2">
        <select v-model="idioma" class="h-9 rounded-md border bg-background px-2 text-sm" aria-label="Idioma">
          <option v-for="i in IDIOMAS_MAQUINA" :key="i" :value="i">{{ rotuloIdioma(i) }}</option>
        </select>
        <div class="relative">
          <Search class="absolute left-2.5 top-1/2 size-4 -translate-y-1/2 text-muted-foreground" />
          <input v-model="busca" class="h-9 w-64 max-w-full rounded-md border bg-background pl-8 pr-3 text-sm" placeholder="Nome, categoria ou número…" />
        </div>
        <select v-model="categoria" class="h-9 rounded-md border bg-background px-2 text-sm" aria-label="Categoria">
          <option value="">Categoria: todas</option>
          <option v-for="c in categoriasOrdenadas" :key="c.id" :value="String(c.id)">{{ c.nome }}{{ c.sumiu ? ' (saiu do fornecedor)' : c.ativa ? '' : ' (inativa)' }}</option>
        </select>
        <select v-model="situacao" class="h-9 rounded-md border bg-background px-2 text-sm" aria-label="Situação">
          <option value="">Situação: todas</option>
          <option v-for="(label, valor) in SITUACAO_RECEITA_MAQUINA_LABEL" :key="valor" :value="valor">{{ label }}</option>
        </select>
        <button v-if="temFiltro" class="text-sm text-muted-foreground underline" @click="limparFiltros">limpar filtros</button>
        <span class="ml-auto text-sm text-muted-foreground">
          {{ filtradas.length }} de {{ contagem.total }}
          <template v-if="contagem.ocultas"> · {{ contagem.ocultas }} ocultas</template>
          <template v-if="contagem.editadas"> · {{ contagem.editadas }} editadas</template>
          <template v-if="contagem.mudaram"> · {{ contagem.mudaram }} mudaram no fornecedor</template>
          <template v-if="emTeste"> · {{ emTeste }} em teste</template>
        </span>
      </div>
      <p v-if="avisoPreferenciaPt" class="text-sm text-muted-foreground">{{ avisoPreferenciaPt }}</p>

      <div v-if="erro" class="rounded-md border border-red-300 bg-red-50 px-3 py-2 text-sm text-red-700 dark:border-red-900 dark:bg-red-950/40 dark:text-red-300">{{ erro }}</div>

      <div class="table-card overflow-x-auto">
        <table class="w-full text-sm">
          <thead>
            <tr>
              <th class="w-16">Foto</th>
              <th>Receita</th>
              <th>Categoria</th>
              <th>Dificuldade</th>
              <th>Idiomas</th>
              <th>Na máquina</th>
            </tr>
          </thead>
          <tbody>
            <tr v-if="carregando && !receitas.length">
              <td colspan="6" class="py-10 text-center text-muted-foreground">Carregando…</td>
            </tr>
            <tr v-else-if="!filtradas.length">
              <td colspan="6" class="py-10 text-center text-muted-foreground">
                <ChefHat class="mx-auto mb-2 size-6 opacity-50" />
                <template v-if="erro && !receitas.length">A lista deste idioma não carregou (o erro está acima).</template>
                <template v-else-if="temFiltro">Nada com esses filtros.</template>
                <template v-else-if="idioma === 'pt-BR'">Nenhuma receita em pt-BR ainda. Abra uma em pt-PT e use "Traduzir para pt-BR".</template>
                <template v-else>Nenhuma receita neste idioma. Use "Sincronizar com o fornecedor" para trazer as receitas.</template>
              </td>
            </tr>
            <tr v-for="r in filtradas" :key="chave(r)" class="cursor-pointer" @click="abrir(r)">
              <td>
                <div class="grid h-10 w-14 place-items-center overflow-hidden rounded-md border bg-muted/30">
                  <img
                    v-if="urlArquivoMaquina(r.imagem) && !imagensQuebradas.has(chave(r))"
                    :src="urlArquivoMaquina(r.imagem) || undefined"
                    :alt="r.nome"
                    class="size-full object-cover"
                    loading="lazy"
                    @error="imagensQuebradas.add(chave(r))"
                  />
                  <ImageOff v-else class="size-4 text-muted-foreground" aria-hidden="true" />
                </div>
              </td>
              <td>
                <div class="font-medium">{{ r.nome }}</div>
                <div class="mt-0.5 flex flex-wrap items-center gap-1">
                  <span class="text-xs text-muted-foreground">nº {{ r.id }}</span>
                  <span v-if="r.editada" class="pill-warning whitespace-nowrap" title="Editada aqui: a máquina recebe a cópia daqui (parâmetros de cozimento inclusive) e a sincronização com o fornecedor não troca">editada</span>
                  <span
                    v-if="r.mudou_no_fornecedor"
                    class="pill-danger whitespace-nowrap"
                    title="O fornecedor mudou a receita depois da edição (ou da tradução) feita aqui: a máquina continua com a cópia daqui, com os tempos e temperaturas de antes. Abra para conferir."
                  >mudou no fornecedor</span>
                  <span v-if="receitaNossa(r)" class="pill-info whitespace-nowrap" title="Criada aqui: edita-se por inteiro no editor">Nossa</span>
                  <span v-if="r.foto_trocada" class="pill-info whitespace-nowrap" title="A foto principal é a nossa, no lugar da do fornecedor">Foto nossa</span>
                  <span v-if="situacaoDaLinhaMaquina(r) === 'teste'" class="pill-warning whitespace-nowrap" title="Só as máquinas de teste recebem">em teste</span>
                  <span v-else-if="!r.publicada && receitaNossa(r)" class="pill-muted whitespace-nowrap" title="Nenhuma máquina recebe">rascunho</span>
                  <span v-else-if="!r.publicada" class="pill-muted whitespace-nowrap" title="Não aparece na máquina">oculta</span>
                </div>
              </td>
              <td class="text-muted-foreground">
                {{ r.categoria_nome || '—' }}
                <span
                  v-if="outrasCategorias(r).length"
                  class="pill-muted whitespace-nowrap"
                  :title="`A máquina também mostra esta receita em: ${outrasCategorias(r).join(', ')}`"
                >+{{ outrasCategorias(r).length }}</span>
              </td>
              <td class="whitespace-nowrap">{{ rotulo(DIFICULDADE_MAQUINA_LABEL, r.dificuldade) }}</td>
              <td>
                <div class="flex flex-wrap gap-1">
                  <button
                    v-for="i in r.idiomas"
                    :key="i"
                    type="button"
                    :class="i === r.idioma ? 'pill-info' : 'pill-muted'"
                    class="font-mono"
                    :title="`Abrir a versão ${IDIOMA_MAQUINA_LABEL[i] ?? i}`"
                    @click.stop="abrir(r, i)"
                  >
                    {{ i }}
                  </button>
                </div>
              </td>
              <td>
                <span v-if="r.sumiu" class="pill-danger whitespace-nowrap" title="O fornecedor tirou esta receita: a máquina não a recebe mais, mesmo publicada">saiu do fornecedor</span>
                <span v-else-if="situacaoDaLinhaMaquina(r) === 'teste'" class="pill-warning whitespace-nowrap" title="Só as máquinas de teste recebem">em teste</span>
                <span v-else-if="!r.publicada" class="pill-muted">{{ rotuloSituacaoLinhaMaquina('rascunho', receitaNossa(r)) }}</span>
                <span v-else-if="categoriaInativa(r)" class="pill-warning whitespace-nowrap" title="Publicada, mas todas as categorias dela estão inativas: a máquina não a mostra">categoria inativa</span>
                <span v-else class="pill-success">publicada</span>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
    </template>

    <AppUranyxMaquinaReceitaGaveta
      v-model:open="gavetaAberta"
      :alvo="alvo"
      :recuo="resumo?.idiomas_recuo"
      @salva="aoSalvar"
      @apagada="aoMudarVersoes"
      @traduzida="aoMudarVersoes"
      @abrir="aoAbrir"
      @duplicar="duplicar"
      @editar="editar"
    />
    <AppUranyxMaquinaNovaReceita
      v-model:open="novaAberta"
      :idiomas="idiomasNova"
      :recuo="resumo?.idiomas_recuo"
      :origem="origemNova"
      @criada="aoCriar"
    />
    <AppUranyxMaquinaCategorias v-model:open="categoriasAbertas" :idioma="idioma" :recuo="resumo?.idiomas_recuo" @mudou="carregarLista" />
    <AppUranyxMaquinaSincronizacoes
      v-model:open="historicoAberto"
      :lista="historico"
      :carregando="carregandoHistorico"
      :erro="erroHistorico"
      :acompanhando="acompanhando"
    />
  </div>
</template>
