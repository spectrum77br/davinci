<script setup lang="ts">
// Cadastros › Venda › Equipe (M-919, M-946 e M-947, Prévia 165, 15/12/2026, pedido do dono): as
// equipes de venda. O Nome daqui é o que as telas mostram (Contas, Usuários, Vendas, Alertas…); o
// código (101, 102…) e o número (1, 2…) não mudam nunca, então renomear não mexe em conta nem em
// pessoa.
// Regras (servidor: routers/equipes.py, /api/equipes):
//  - nome obrigatório, até 120, único sem diferenciar maiúscula nem acento;
//  - Fornecedor (da lista de Cadastros › Financeiro › Fornecedor) e Comissão (0 a 100%, até 2 casas)
//    são opcionais; aqui a comissão é só cadastro;
//  - a lixeira EXCLUI DE VEZ; equipe em uso (contas, pessoas ou respostas prontas) só sai passando tudo
//    para outra ("Passar para", components/EquipeExcluirJanela.vue). Nunca "Sem equipe": quem fica sem
//    equipe vê as contas de todas.
// M-1103 (Financeiro passo 3, 18/12/2026): o campo, a coluna e o Excel dizem "Parceiro" (Fornecedor e
// Cliente viraram o Parceiro); a lista traz os parceiros ATIVOS em A–Z (GET /api/financeiro/parceiros
// ?ativos=1) e o da linha, mesmo inativo, segue no campo. Nomes internos (fornecedor_id) não mudam.
// M-1106 (Financeiro passo 3, 18/12/2026): "Empresa pagadora" (a empresa que paga a comissão da equipe, M-1105)
// depois do Parceiro: na tabela, no Layout, no Excel e na ajuda; na janela, um campo opcional embaixo do
// Parceiro com as empresas de GET /api/companies (A–Z, pelo apelido) e o "—". O PATCH só a leva se mudar.
// Quem vê e mexe: só administrador (a aba `adminOnly`, a página com o middleware `admin` e o servidor).
// Os botões ainda conferem o isAdmin (desligados com a dica) para quem deixa de ser administrador com a
// tela aberta.
// Formato dos cadastros simples (molde: Cadastros › Marketing › Tipos): barra Layout | Excel |
// Atualizar | + Incluir e, à direita, a peça da M-550 ("3 equipes · 0 selecionadas"); a tabela como a
// da Venda › Categoria; clicar na linha (ou Enter) abre a janela de editar.
import { computed, ref } from 'vue'
import { AlertCircle, ChevronDown, Download, Loader2, Plus, RefreshCw, X } from 'lucide-vue-next'
import { PopoverContent, PopoverPortal, PopoverRoot, PopoverTrigger } from 'reka-ui'
import { erroLote, numeroLote, rotaDeLote, useSelecaoLote, type SelecaoLote } from '~/composables/useSelecaoLote'
import { csvDoExcel } from '~/lib/acessoGrupos'
import { isoToday } from '~/lib/date'
import { compararNomes } from '~/lib/equipes'

definePageMeta({
  path: '/cadastros/venda-equipe',
  middleware: ['admin'],
})

// A ajuda da tela (o "?" do topo).
useAjuda({
  titulo: 'Cadastros',
  conteudo: [
    {
      titulo: 'Como ler a tabela',
      itens: [
        { termo: 'Nome', texto: 'o nome da equipe nas outras telas (Contas, Usuários, Vendas, Alertas…). Mudar o nome não mexe nas contas nem nas pessoas.' },
        { termo: 'Parceiro', texto: 'de Cadastros › Financeiro › Parceiro. Opcional.' },
        { termo: 'Empresa pagadora', texto: 'a empresa que paga a comissão da equipe (Cadastros › Empresas). Opcional.' },
        { termo: 'Comissão', texto: 'a porcentagem da equipe, de 0 a 100. Opcional.' },
        { termo: 'Contas', texto: 'quantas contas ativas são da equipe; passe o mouse para ver quais. A equipe da conta se troca em Cadastros › Contas.' },
        { termo: 'Usuários', texto: 'as pessoas da equipe, sem suspensos nem administradores. A equipe da pessoa se troca na janela do usuário.' },
        { termo: 'Editar', texto: 'clique na linha.' },
      ],
    },
    {
      titulo: 'Barra de botões',
      itens: [
        { termo: 'Layout', texto: 'filtra as linhas por coluna (Marcar todas · Limpar). Com filtro ligado, o botão fica cheio.' },
        { termo: 'Excel', texto: 'baixa todas as equipes, com o nome de cada conta.' },
        { termo: 'Atualizar', texto: 'busca a lista de novo (e limpa a seleção).' },
        { termo: '+ Incluir', texto: 'equipe nova (o nome não pode repetir).' },
        { termo: 'Lixeira', texto: 'exclui de vez. Com contas, pessoas ou respostas prontas, escolha para qual equipe elas passam.' },
      ],
    },
  ],
})

const ROTA = '/api/equipes'
const ROTA_FORNECEDORES = '/api/financeiro/parceiros?ativos=1'
const ROTA_EMPRESAS = '/api/companies'
const SO_ADMIN = 'Só administrador'
const NOME_MAX = 120
const VAZIO = '—'
const ERRO_COMISSAO = 'Comissão inválida: use de 0 a 100, com até 2 casas.'

type Fornecedor = { id: string; nome: string }
type Empresa = { id: string; nome: string } // o nome é o apelido
type Linha = {
  id: number
  numero: number
  nome: string
  fornecedor?: Fornecedor | null
  empresa?: Empresa | null
  comissao?: number | null
  contas: { conta: string; plataforma: string }[]
  usuarios: string[]
}

const { api } = useApi()
const isAdmin = useIsAdmin()

const equipes = ref<Linha[]>([])
// `lido` = a última leitura deu certo.
const lido = ref(false)
const carregando = ref(false)
const erro = ref<string | null>(null)

async function carregar() {
  carregando.value = true
  erro.value = null
  try {
    const r = await api<Linha[]>(`${ROTA}/cadastro`)
    equipes.value = (Array.isArray(r) ? r : []).sort((a, b) => compararNomes(a.nome, b.nome))
    lido.value = true
  } catch (e: any) {
    lido.value = false
    erro.value = erroLote(e)
  } finally {
    carregando.value = false
  }
}

// ── O texto de cada célula ────────────────────────────────────────────
// 0.4 → "0,40"; sem comissão, vazio (o zero vale).
function comissaoNaTela(n: number | null | undefined): string {
  return n == null ? '' : Number(n).toFixed(2).replace('.', ',')
}
// "conta (Plataforma) · …" em A–Z (a dica das Contas, a janela e o Excel).
function nomesDasContas(e: Linha): string {
  return (e.contas ?? []).map((c) => `${c.conta} (${c.plataforma})`).sort(compararNomes).join(' · ')
}
type Coluna = 'nome' | 'fornecedor' | 'empresa' | 'comissao' | 'contas' | 'usuarios'
function celula(e: Linha, coluna: Coluna): string {
  switch (coluna) {
    case 'nome': return e.nome
    case 'fornecedor': return e.fornecedor?.nome || VAZIO
    case 'empresa': return e.empresa?.nome || VAZIO
    case 'comissao': return e.comissao == null ? VAZIO : `${comissaoNaTela(e.comissao)}%`
    case 'contas': return e.contas?.length ? numeroLote(e.contas.length) : VAZIO
    case 'usuarios': return [...(e.usuarios ?? [])].sort(compararNomes).join(', ') || VAZIO
  }
}

// ── Layout ▾: um filtro por coluna, pelo texto da célula ──────────────
// Guarda as DESMARCADAS (vazio = tudo marcado; valor novo entra marcado). Só na tela.
const FILTROS: { coluna: Coluna; titulo: string; largura: string }[] = [
  { coluna: 'nome', titulo: 'Nome', largura: 'sm:w-[170px]' },
  { coluna: 'fornecedor', titulo: 'Parceiro', largura: 'sm:w-[170px]' },
  { coluna: 'empresa', titulo: 'Empresa pagadora', largura: 'sm:w-[170px]' },
  { coluna: 'comissao', titulo: 'Comissão', largura: 'sm:w-[150px]' },
  { coluna: 'contas', titulo: 'Contas', largura: 'sm:w-[150px]' },
  { coluna: 'usuarios', titulo: 'Usuários', largura: 'sm:w-[200px]' },
]
const desmarcadas = ref<Record<Coluna, string[]>>({ nome: [], fornecedor: [], empresa: [], comissao: [], contas: [], usuarios: [] })
// Os valores de todas as equipes, sem repetir, em A–Z com o número pelo valor (a Comissão e as Contas
// ficam na ordem do número) e o "—" no fim.
const opcoesFiltro = computed(() =>
  Object.fromEntries(
    FILTROS.map((f) => [
      f.coluna,
      [...new Set(equipes.value.map((e) => celula(e, f.coluna)))].sort(
        (a, b) => Number(a === VAZIO) - Number(b === VAZIO) || compararNomes(a, b),
      ),
    ]),
  ) as Record<Coluna, string[]>,
)
const marcado = (coluna: Coluna, valor: string) => !desmarcadas.value[coluna].includes(valor)
function alternarFiltro(coluna: Coluna, valor: string, marcar: boolean) {
  const resto = desmarcadas.value[coluna].filter((v) => v !== valor)
  desmarcadas.value = { ...desmarcadas.value, [coluna]: marcar ? resto : [...resto, valor] }
}
function marcarFiltro(coluna: Coluna, marcar: boolean) {
  desmarcadas.value = { ...desmarcadas.value, [coluna]: marcar ? [] : [...opcoesFiltro.value[coluna]] }
}
const filtroLigado = computed(() => FILTROS.some((f) => opcoesFiltro.value[f.coluna].some((v) => !marcado(f.coluna, v))))
const visiveis = computed(() => equipes.value.filter((e) => FILTROS.every((f) => marcado(f.coluna, celula(e, f.coluna)))))

// ── Seleção e lixeira (a peça da M-550) ───────────────────────────────
// Exclui de vez. A janela pergunta ao servidor antes (só conferir) e mostra o uso de cada uma; com
// alguma em uso, o Excluir só liga com o destino escolhido ('' = nenhum; zera a cada janela).
const destino = ref('')
const rotaLote = rotaDeLote<Linha>({
  api,
  url: `${ROTA}/excluir-varios`,
  idDe: (e) => e.id,
  corpo: () => ({ transferir_para: destino.value ? Number(destino.value) : null }),
})
const selecao: SelecaoLote<Linha> = useSelecaoLote<Linha>({
  itens: visiveis,
  idDe: (e) => e.id,
  nomeDe: (e) => e.nome,
  singular: 'equipe',
  plural: 'equipes',
  genero: 'a',
  limparAo: [desmarcadas],
  excluir: {
    pode: isAdmin,
    dica: SO_ADMIN,
    titulo: (itens) => `Excluir ${numeroLote(itens.length)} ${itens.length === 1 ? 'equipe' : 'equipes'}`,
    detalhe: rotaLote.detalhe,
    lote: rotaLote.lote,
    aoAbrir: () => {
      destino.value = ''
    },
    podeConfirmar: () =>
      !!destino.value || !Object.values(selecao.detalhes ?? {}).some((d) => typeof d === 'object' && d.em_uso === true),
  },
  aoTerminar: () => carregar(), // a releitura não limpa as recusadas
})
function atualizar() {
  selecao.limpar()
  return carregar()
}

// ── Excel ─────────────────────────────────────────────────────────────
// Todas as equipes (com ou sem filtro), na ordem da tela, com o nome das contas. A Comissão vai sem o
// "%" (vazia, em branco), para o Excel ler como número.
function baixarExcel() {
  if (!equipes.value.length) return
  const linhas = [
    ['Nome', 'Parceiro', 'Empresa pagadora', 'Comissão (%)', 'Contas', 'Usuários'],
    ...equipes.value.map((e) => [
      e.nome,
      celula(e, 'fornecedor'),
      celula(e, 'empresa'),
      comissaoNaTela(e.comissao),
      nomesDasContas(e) || VAZIO,
      celula(e, 'usuarios'),
    ]),
  ]
  const url = URL.createObjectURL(new Blob([csvDoExcel(linhas)], { type: 'text/csv;charset=utf-8' }))
  const a = document.createElement('a')
  a.href = url
  a.download = `cadastros-venda-equipe-${isoToday()}.csv`
  a.click()
  URL.revokeObjectURL(url)
}

// ── + Incluir e editar (a janela) ─────────────────────────────────────
const cadAberto = ref(false)
const cadEditando = ref<Linha | null>(null)
const cadNome = ref('')
const cadFornecedor = ref('') // o id; '' = sem fornecedor
const cadEmpresa = ref('') // M-1106: o id da Empresa pagadora; '' = sem empresa
const cadComissao = ref('')
const cadErro = ref<string | null>(null)
const cadSalvando = ref(false)

// A lista do campo Parceiro: lida a cada abertura (o cadastro Financeiro pode ter mudado). O da linha
// sempre aparece, mesmo que tenha saído da lista (inativo) ou que a leitura falhe.
const fornecedores = ref<Fornecedor[]>([])
const fornecedoresErro = ref<string | null>(null)
const fornecedoresDoCampo = computed(() => {
  const lista = [...fornecedores.value]
  const f = cadEditando.value?.fornecedor
  if (f && !lista.some((x) => x.id === f.id)) lista.push(f)
  return lista.sort((a, b) => compararNomes(a.nome, b.nome))
})
async function lerFornecedores() {
  fornecedoresErro.value = null
  try {
    const r = await api<Fornecedor[]>(ROTA_FORNECEDORES)
    fornecedores.value = Array.isArray(r) ? r : []
  } catch (e: any) {
    fornecedoresErro.value = `Não foi possível ler os parceiros: ${erroLote(e)}`
  }
}

// M-1106: a lista do campo Empresa pagadora (GET /api/companies, A–Z pelo apelido), lida a cada abertura. A da
// linha sempre aparece, mesmo que a leitura falhe.
const empresas = ref<Empresa[]>([])
const empresasErro = ref<string | null>(null)
const empresasDoCampo = computed(() => {
  const lista = [...empresas.value]
  const atual = cadEditando.value?.empresa
  if (atual && !lista.some((x) => x.id === atual.id)) lista.push(atual)
  return lista.sort((a, b) => compararNomes(a.nome, b.nome))
})
async function lerEmpresas() {
  empresasErro.value = null
  try {
    const r = await api<{ id: string; apelido?: string | null }[]>(ROTA_EMPRESAS)
    empresas.value = (Array.isArray(r) ? r : []).map((c) => ({ id: String(c.id), nome: String(c.apelido ?? '') }))
  } catch (e: any) {
    empresasErro.value = `Não foi possível ler as empresas: ${erroLote(e)}`
  }
}

// "0,4", "0.40" ou "7": de 0 a 100, até 2 casas (a mesma leitura do Imposto de Contas › Consórcio).
// Vazio = null (sem comissão); o resto (texto, negativo, 3 casas) = undefined.
function lerPercentual(texto: string): number | null | undefined {
  if (!texto.trim()) return null
  const m = /^\s*(\d{1,3})(?:[.,](\d{1,2}))?\s*$/.exec(texto)
  if (!m) return undefined
  const n = Number(`${m[1]}.${m[2] ?? '0'}`)
  return n <= 100 ? n : undefined
}

function abrirCadastro(e: Linha | null = null) {
  if (!isAdmin.value) return
  cadAberto.value = true
  cadEditando.value = e
  cadNome.value = e?.nome ?? ''
  cadFornecedor.value = e?.fornecedor?.id ?? ''
  cadEmpresa.value = e?.empresa?.id ?? ''
  cadComissao.value = comissaoNaTela(e?.comissao)
  cadErro.value = null
  void lerFornecedores()
  void lerEmpresas()
}
function fecharCadastro() {
  if (cadSalvando.value) return
  cadAberto.value = false
  cadEditando.value = null
}

async function salvarCadastro() {
  // O Enter no campo chega aqui mesmo com o Salvar desligado: sem isto, Enter duas vezes manda duas vezes.
  if (cadSalvando.value || !isAdmin.value) return
  const antes = cadEditando.value
  const nome = cadNome.value.trim()
  if (!nome) {
    cadErro.value = 'Digite o nome da equipe.'
    return
  }
  const comissao = lerPercentual(cadComissao.value)
  if (comissao === undefined) {
    cadErro.value = ERRO_COMISSAO
    return
  }
  const fornecedor = cadFornecedor.value || null
  // Nova: o fornecedor e a comissão só se preenchidos. Editar: só o que mudou (vazio vai null e tira).
  const body: Record<string, unknown> = {}
  if (!antes || nome !== antes.nome) body.nome = nome
  if (fornecedor !== (antes?.fornecedor?.id ?? null)) body.fornecedor_id = fornecedor
  const empresa = cadEmpresa.value || null
  if (empresa !== (antes?.empresa?.id ?? null)) body.company_id = empresa
  if (comissao !== (antes?.comissao == null ? null : Number(antes.comissao))) body.comissao = comissao
  cadSalvando.value = true
  cadErro.value = null
  try {
    if (!antes) await api(ROTA, { method: 'POST', body })
    else if (Object.keys(body).length) await api(`${ROTA}/${antes.id}`, { method: 'PATCH', body })
    cadSalvando.value = false
    fecharCadastro()
    await carregar()
  } catch (e: any) {
    cadErro.value = erroLote(e)
  } finally {
    cadSalvando.value = false
  }
}

await carregar()
</script>

<template>
  <div class="space-y-4 lg:-mb-[3px]">
    <!-- O topo de Cadastros: o título, as três fileiras (Cadastros › Venda › Equipe) e a barra. -->
    <CadastrosTopo>
      <CadastrosSubAbas />
      <template #barra>
        <PopoverRoot>
          <PopoverTrigger as-child>
            <button
              type="button"
              class="btn btn-sm h-7 py-0"
              :class="{ 'border-primary bg-primary text-primary-foreground hover:bg-primary/90 hover:text-primary-foreground': filtroLigado }"
              :title="filtroLigado ? 'Filtrar as linhas (há filtro ligado)' : 'Filtrar as linhas'"
              data-acao="layout"
            >
              Layout
              <ChevronDown class="h-3 w-3 ml-1" />
            </button>
          </PopoverTrigger>
          <PopoverPortal>
            <PopoverContent
              side="bottom"
              align="start"
              :side-offset="4"
              :collision-padding="8"
              data-menu-layout
              class="z-[70] max-w-[calc(100vw-16px)] max-h-[var(--reka-popover-content-available-height)] overflow-y-auto rounded-md border bg-background p-2 shadow-lg"
            >
              <!-- Sem largura para os filtros, eles quebram para a linha de baixo. -->
              <div class="flex flex-col gap-3 sm:flex-row sm:flex-wrap">
                <div v-for="f in FILTROS" :key="f.coluna" class="min-w-0" :class="f.largura" :data-filtro="f.coluna">
                  <div class="px-1 pb-1 text-[11px] font-semibold">{{ f.titulo }}</div>
                  <div class="flex items-center gap-2 px-1 pb-1 text-[11px]">
                    <button type="button" class="text-primary hover:underline" :data-acao="`${f.coluna}-marcar-todas`" @click="marcarFiltro(f.coluna, true)">Marcar todas</button>
                    <span class="text-muted-foreground">·</span>
                    <button type="button" class="text-primary hover:underline" :data-acao="`${f.coluna}-limpar`" @click="marcarFiltro(f.coluna, false)">Limpar</button>
                  </div>
                  <div class="max-h-60 overflow-y-auto border-t pt-1">
                    <label
                      v-for="v in opcoesFiltro[f.coluna]"
                      :key="v"
                      class="flex cursor-pointer items-center gap-2 rounded px-1 py-1 text-xs font-normal hover:bg-muted/50"
                      :title="v"
                    >
                      <input
                        type="checkbox"
                        class="size-4 shrink-0 accent-primary"
                        :checked="marcado(f.coluna, v)"
                        :data-valor="v"
                        @change="alternarFiltro(f.coluna, v, ($event.target as HTMLInputElement).checked)"
                      />
                      <span class="truncate">{{ v }}</span>
                    </label>
                  </div>
                </div>
              </div>
            </PopoverContent>
          </PopoverPortal>
        </PopoverRoot>
        <button
          type="button"
          class="btn btn-sm h-7 py-0"
          :disabled="!equipes.length"
          title="Baixar todas as informações desta tabela"
          data-acao="excel"
          @click="baixarExcel"
        >
          <Download class="h-4 w-4 mr-1" /> Excel
        </button>
        <button type="button" class="btn btn-sm btn-primary h-7 py-0" :disabled="carregando" data-acao="atualizar" @click="atualizar">
          <RefreshCw class="size-4 mr-1" :class="{ 'animate-spin': carregando }" /> Atualizar
        </button>
        <button
          type="button"
          class="btn btn-sm h-7 py-0"
          :disabled="!isAdmin"
          :title="isAdmin ? undefined : SO_ADMIN"
          data-acao="incluir"
          @click="abrirCadastro()"
        >
          <Plus class="size-4 mr-1" /> Incluir
        </button>
        <!-- À direita: Selecionar todos | lixeira | "3 equipes · 0 selecionadas" ×, terminando na borda da
             tabela (48rem). A janela ganha o destino das em uso. -->
        <SelecaoLoteBarra :selecao="selecao" class="mr-[max(0px,calc(100%_-_48rem))]">
          <template #janela="{ itens, detalhes }">
            <EquipeExcluirJanela v-model="destino" :itens="itens" :equipes="equipes" :detalhes="detalhes" />
          </template>
        </SelecaoLoteBarra>
      </template>
    </CadastrosTopo>

    <div v-if="erro" class="max-w-3xl rounded border border-destructive/50 bg-destructive/10 px-3 py-2 text-sm text-destructive flex items-center gap-2" role="alert">
      <AlertCircle class="h-4 w-4 shrink-0" /> {{ erro }}
    </div>

    <!-- O fim da lixeira: "2 excluídas", o que foi para onde e, em vermelho, as recusadas com o motivo. -->
    <SelecaoLoteResultado :selecao="selecao" class="max-w-3xl" />

    <!-- Tabela no padrão do tema (.tabela-padrao), uma moldura só, de 48rem, como a Venda › Categoria:
         cabeçalho de 24px, linhas de 34px. A partir de 1024px rola por dentro, com o cabeçalho preso. A
         caixinha de seleção, o Nome à esquerda (A–Z, "Equipe 2" antes de "Equipe 10") e o resto no
         centro. Clicar na linha (Tab até ela e Enter) abre a janela de editar. -->
    <div class="rounded border-[0.75px] overflow-x-auto lg:overflow-auto lg:max-h-[max(240px,calc(100vh-340px))] max-w-3xl" data-tabela-equipes>
      <table class="tabela-padrao w-full text-sm border-collapse">
        <thead class="sticky top-0 z-10">
          <tr>
            <th class="h-6 w-8 px-2 py-0 align-middle" aria-label="Seleção" data-coluna="selecao"></th>
            <th class="h-6 px-2 py-0 align-middle whitespace-nowrap text-left" data-coluna="nome">Nome</th>
            <th class="h-6 px-2 py-0 align-middle whitespace-nowrap" data-coluna="fornecedor">Parceiro</th>
            <th class="h-6 px-2 py-0 align-middle whitespace-nowrap" data-coluna="empresa">Empresa pagadora</th>
            <th class="h-6 px-2 py-0 align-middle whitespace-nowrap" data-coluna="comissao">Comissão</th>
            <th class="h-6 px-2 py-0 align-middle whitespace-nowrap" data-coluna="contas">Contas</th>
            <th class="h-6 px-2 py-0 align-middle whitespace-nowrap" data-coluna="usuarios">Usuários</th>
          </tr>
        </thead>
        <tbody>
          <tr v-if="!visiveis.length">
            <td colspan="7" class="py-6 text-center text-xs text-muted-foreground" data-vazio>
              <Loader2 v-if="carregando" class="inline h-4 w-4 animate-spin" />
              {{ carregando ? 'Carregando…' : lido && !equipes.length ? 'Nenhuma equipe.' : lido ? 'Nenhuma equipe com esses filtros.' : 'Nenhuma linha.' }}
            </td>
          </tr>
          <tr
            v-for="e in visiveis"
            :key="e.id"
            class="h-[34px]"
            :class="{ 'cursor-pointer': isAdmin }"
            :tabindex="isAdmin ? 0 : undefined"
            :data-linha="e.nome"
            @click="abrirCadastro(e)"
            @keydown.enter.self="abrirCadastro(e)"
          >
            <td class="px-2 py-1 text-center" data-coluna="selecao" @click.stop>
              <SelecaoLoteCaixa :selecao="selecao" :item="e" />
            </td>
            <td class="px-2 py-1 text-left" data-celula="nome">{{ e.nome }}</td>
            <td class="px-2 py-1" data-celula="fornecedor">{{ celula(e, 'fornecedor') }}</td>
            <td class="px-2 py-1" data-celula="empresa">{{ celula(e, 'empresa') }}</td>
            <td class="px-2 py-1 whitespace-nowrap" data-celula="comissao">{{ celula(e, 'comissao') }}</td>
            <td class="px-2 py-1 whitespace-nowrap" data-celula="contas">
              <span v-if="e.contas?.length" class="underline decoration-dotted underline-offset-2" :title="nomesDasContas(e)">{{ celula(e, 'contas') }}</span>
              <template v-else>{{ VAZIO }}</template>
            </td>
            <td class="px-2 py-1" data-celula="usuarios">{{ celula(e, 'usuarios') }}</td>
          </tr>
        </tbody>
      </table>
    </div>

    <!-- + Incluir e editar: Nome, Parceiro, Empresa pagadora e Comissão; no editar, as Contas e os Usuários só aparecem. -->
    <div
      v-if="cadAberto"
      class="fixed inset-0 z-50 !mt-0 flex items-center justify-center bg-black/40 p-4"
      data-janela="cadastro"
      @click.self="fecharCadastro"
    >
      <div class="max-h-[92vh] w-full max-w-sm overflow-y-auto rounded-lg border border-border bg-background p-4 shadow-xl space-y-3">
        <div class="flex items-center justify-between">
          <h3 class="font-semibold text-sm">{{ cadEditando ? 'Editar equipe' : 'Incluir equipe' }}</h3>
          <button type="button" class="p-1 hover:bg-muted rounded" title="Fechar" @click="fecharCadastro"><X class="h-4 w-4" /></button>
        </div>
        <div v-if="cadErro" class="rounded border border-destructive/50 bg-destructive/10 px-3 py-2 text-xs text-destructive flex items-center gap-2" role="alert" data-aviso="erro">
          <AlertCircle class="h-3.5 w-3.5 shrink-0" /> {{ cadErro }}
        </div>
        <label class="block text-xs text-muted-foreground">
          Nome *
          <input
            v-model="cadNome"
            type="text"
            :maxlength="NOME_MAX"
            placeholder="ex.: Equipe 4"
            class="mt-1 w-full text-sm border rounded px-2 py-1 bg-background text-foreground"
            data-campo="cadastro-nome"
            @keydown.enter="salvarCadastro"
          />
        </label>
        <div class="space-y-1">
          <label class="block text-xs text-muted-foreground">
            Parceiro
            <select
              v-model="cadFornecedor"
              class="mt-1 w-full text-sm border rounded px-2 py-1 bg-background text-foreground"
              data-campo="cadastro-fornecedor"
            >
              <option value="">—</option>
              <option v-for="f in fornecedoresDoCampo" :key="f.id" :value="f.id">{{ f.nome }}</option>
            </select>
          </label>
          <p v-if="fornecedoresErro" class="text-[11px] text-destructive" role="alert" data-aviso="fornecedores-erro">{{ fornecedoresErro }}</p>
          <p class="text-[11px] text-muted-foreground">Da lista de Cadastros › Financeiro › Parceiro. Opcional.</p>
        </div>
        <div class="space-y-1">
          <label class="block text-xs text-muted-foreground">
            Empresa pagadora
            <select
              v-model="cadEmpresa"
              class="mt-1 w-full text-sm border rounded px-2 py-1 bg-background text-foreground"
              data-campo="cadastro-empresa"
            >
              <option value="">—</option>
              <option v-for="c in empresasDoCampo" :key="c.id" :value="c.id">{{ c.nome }}</option>
            </select>
          </label>
          <p v-if="empresasErro" class="text-[11px] text-destructive" role="alert" data-aviso="empresas-erro">{{ empresasErro }}</p>
          <p class="text-[11px] text-muted-foreground">A empresa que paga a comissão da equipe. Opcional.</p>
        </div>
        <div class="space-y-1">
          <label class="block text-xs text-muted-foreground">
            Comissão
            <span class="mt-1 flex items-center gap-1.5">
              <input
                v-model="cadComissao"
                type="text"
                inputmode="decimal"
                placeholder="0,00"
                class="w-28 text-right text-sm border rounded px-2 py-1 bg-background text-foreground"
                data-campo="cadastro-comissao"
                @keydown.enter="salvarCadastro"
              />
              <span class="text-sm text-foreground">%</span>
            </span>
          </label>
          <p class="text-[11px] text-muted-foreground">Porcentagem, de 0 a 100, com até 2 casas. Opcional.</p>
        </div>
        <div v-if="cadEditando" class="space-y-2 rounded border bg-muted/40 px-3 py-2 text-xs" data-so-leitura>
          <p class="break-words"><span class="font-semibold">Contas:</span> {{ nomesDasContas(cadEditando) || VAZIO }}</p>
          <p class="break-words"><span class="font-semibold">Usuários:</span> {{ celula(cadEditando, 'usuarios') }}</p>
          <p class="text-[11px] text-muted-foreground">A equipe da conta se troca em Cadastros › Contas; a da pessoa, na janela do usuário.</p>
        </div>
        <div class="flex justify-end gap-2">
          <Button size="sm" variant="ghost" :disabled="cadSalvando" @click="fecharCadastro">Cancelar</Button>
          <Button size="sm" :disabled="cadSalvando || !isAdmin" :title="isAdmin ? undefined : SO_ADMIN" data-acao="salvar-cadastro" @click="salvarCadastro">
            <Loader2 v-if="cadSalvando" class="size-4 mr-1 animate-spin" /> Salvar
          </Button>
        </div>
      </div>
    </div>
  </div>
</template>
