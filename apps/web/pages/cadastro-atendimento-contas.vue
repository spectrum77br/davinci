<script setup lang="ts">
// Cadastros › Atendimento › Contas (M-731, Harry 10/12/2026, Prévia 138, 3 de 3). Era a aba "Contas
// e modo" do Atendimento (components/AtendimentoCanais.vue), que saiu. Mostra TODAS as caixas das
// contas (hoje 131) — o GET /api/atendimento/canais de sempre, no escopo de quem vê —, uma linha por
// conta × caixa. Pedido do dono: "Mostrar as 131"; "agente ativado ou desativado"; "resumir o erro…
// passando o mouse mostra o tempo em aberto e observações"; o Modo: "excluir".
//
// Colunas (todas centralizadas e com a mesma largura): caixinha | Plataforma | Conta | Caixa (os
// tipos reais: Zap, E-mail, Chat, Pergunta, Pós-venda, Comentário, SAC, Carrinho) | Última leitura
// (só as horas desde a última leitura boa; "—" se nunca leu) | Erro (SÓ o erro em aberto, pelo
// `status` da API — lib/atendimentoCadastros, `erroEmAberto` —, em poucas palavras; o mouse mostra
// "Em aberto: N h" (sem ler desde a última leitura boa) e "Observações:" com a mensagem inteira;
// lendo normalmente, "—", e o mouse mostra o último erro, se houve, como "Já passou") | Agente
// ("Ativado"/"Desativado", texto simples).
// Barra: Buscar conta… | Plataforma | Caixa | Layout (a caixinha de cada coluna e o "Filtrar" em
// todas, o padrão da M-721) | Excel | Atualizar | + Incluir e, à direita, Selecionar todos | lixeira
// | "N contas · N selecionadas".
//
// O MODO saiu da tela (o dono: "excluir"): cada caixa continua no modo que tem hoje — o banco, a
// rota (PATCH /canais, que segue aceitando o modo) e o comportamento não mudam.
// O AGENTE: ligar e desligar continua só para administrador (o mesmo `isAdmin` da aba de antes: admin
// que mexe), ao editar a conta (clicar na linha). Na mesma janela ficam, também só para admin, os
// outros ajustes que moravam ao lado do Modo, para nada se perder: "Responder continuação" (Reels do
// Instagram) e, nas caixas que estão no Automático, as categorias que saem sozinhas e os assuntos do
// agente (desmarcar não pode esperar).
// A LIXEIRA e o + INCLUIR ficam DESLIGADOS, com a explicação na dica: não há rota de apagar caixa
// (apagar o canal leva junto a régua dele e a caixa volta sozinha na leitura seguinte) nem de incluir
// (as caixas nascem sozinhas na primeira leitura de cada integração). Ficou como pergunta ao Eduardo.
// Permissão: a de quem via "Contas e modo" (a chave `atendimento` do /me, middleware `atendimento`) E, desde a
// Prévia 176 (17/12/2026, dono: "Caixinha própria"), a caixinha Cadastros › Atendimento › Contas
// (`cadastro_atendimento` "ver"; o administrador passa nela, middleware `permission`).
import { computed, reactive, ref } from 'vue'
import { AlertCircle, Download, Loader2, Plus, RefreshCw, Search, X } from 'lucide-vue-next'
import {
  ASSUNTOS_ORIENTACAO,
  ASSUNTOS_SO_PESSOA_NO_AGENTE,
  canalLabel,
  categoriaLabel,
  categoriasLiberaveis,
  comoLista,
  comoObjeto,
  erroDaApi,
  orientacaoLabel,
  plataformaInfo,
  useRelogio,
  type Canal,
} from '~/components/AtendimentoPlataforma.vue'
import { useOrdemColunas } from '~/composables/useOrdemColunas'
import { useSelecaoLote } from '~/composables/useSelecaoLote'
import { csvDoExcel } from '~/lib/acessoGrupos'
import { VAZIO, ativadoTexto, dicaDoErro, erroEmAberto, horasDesde, resumoDaCaixa } from '~/lib/atendimentoCadastros'
import { isoToday } from '~/lib/date'
import { chaveNome, opcoesDeNomes, passaBusca, passaCaixas, type OpcaoFiltro } from '~/lib/importacaoFiltros'

definePageMeta({
  path: '/cadastros/atendimento-contas',
  middleware: ['atendimento', 'permission'],
  permission: { resource: 'cadastro_atendimento', action: 'view' },
})

useAjuda({
  titulo: 'Cadastros',
  conteudo: [
    {
      titulo: 'Como ler a tabela',
      itens: [
        { termo: 'Caixa', texto: 'o tipo de caixa da conta: Zap, E-mail, Chat, Pergunta, Pós-venda, Comentário, SAC ou Carrinho.' },
        { termo: 'Última leitura', texto: 'há quantas horas o DaVinci leu a caixa sem erro. "—" = nunca leu.' },
        { termo: 'Erro', texto: 'o erro que está em aberto agora (a caixa não está sendo lida), resumido. "—" = lendo normalmente. Passe o mouse para ver há quanto tempo está sem ler e a mensagem inteira; numa caixa que voltou a ler, o mouse mostra o último erro, que já passou.' },
        { termo: 'Agente', texto: 'se o agente (Claude) responde nesta caixa. Só administrador liga ou desliga, clicando na linha.' },
      ],
    },
  ],
})

type ChaveColuna = 'plataforma' | 'conta' | 'caixa' | 'ultima_leitura' | 'erro' | 'agente'
const COLUNAS: ReadonlyArray<{ chave: ChaveColuna; rotulo: string }> = [
  { chave: 'plataforma', rotulo: 'Plataforma' },
  { chave: 'conta', rotulo: 'Conta' },
  { chave: 'caixa', rotulo: 'Caixa' },
  { chave: 'ultima_leitura', rotulo: 'Última leitura' },
  { chave: 'erro', rotulo: 'Erro' },
  { chave: 'agente', rotulo: 'Agente' },
]
const DICA_LIXEIRA = 'Desligada por enquanto: ainda não existe como tirar uma caixa do cadastro. A caixa volta sozinha na leitura seguinte e apagar levaria junto a régua dela — o Eduardo decide como deve ser.'
const DICA_INCLUIR = 'Desligado por enquanto: as caixas aparecem sozinhas na primeira leitura de cada integração (Temu e AliExpress pelo robô do Mac mini; o Zap em Cadastros › Atendimento › Zap). O Eduardo decide se deve haver inclusão à mão.'

const { api } = useApi()
const toasts = useToasts()
const auth = useAuthStore()
const ehAdmin = useIsAdmin()
// A mesma régua da aba de antes (pages/atendimento.vue, `isAdmin`): o administrador que MEXE
// (ATENDIMENTO_USUARIOS) — só ele liga e desliga o agente.
const mexe = computed(() => auth.user?.atendimento_mexe === true)
const isAdmin = computed(() => mexe.value && ehAdmin.value)
const agora = useRelogio()

const canais = ref<Canal[]>([])
const lido = ref(false)
const carregando = ref(false)
const erro = ref<string | null>(null)

async function carregar() {
  carregando.value = true
  erro.value = null
  try {
    canais.value = comoLista<Canal>(await api<unknown>('/api/atendimento/canais'), 'canais')
    lido.value = true
  } catch (e: any) {
    erro.value = erroDaApi(e, 'Não consegui carregar as contas').texto
  } finally {
    carregando.value = false
  }
}

const nomePlataforma = (codigo: string | null | undefined) => (codigo ? plataformaInfo(codigo).nome : '')
const contaDe = (c: Canal) => c.conta || ''

// O texto de cada célula: a tela, a busca, o "Filtrar" e o Excel ('' = "—" na tela).
function textoDaCelula(c: Canal, coluna: ChaveColuna): string {
  switch (coluna) {
    case 'plataforma': return nomePlataforma(c.plataforma)
    case 'conta': return contaDe(c)
    case 'caixa': return canalLabel(c.canal)
    case 'ultima_leitura': return horasDesde(c.ultimo_ok_em, agora.value)
    case 'erro': return resumoDaCaixa(c)
    case 'agente': return ativadoTexto(c.agente)
  }
}

// Plataforma, Conta e Caixa (pelo nome que aparece).
const AZ = new Intl.Collator('pt-BR', { numeric: true, sensitivity: 'base' })
const todas = computed(() => [...canais.value].sort((a, b) =>
  AZ.compare(nomePlataforma(a.plataforma), nomePlataforma(b.plataforma))
  || AZ.compare(contaDe(a), contaDe(b))
  || AZ.compare(canalLabel(a.canal), canalLabel(b.canal))
  || AZ.compare(a.id, b.id)))

// ── colunas (Layout) ─────────────────────────────────────────────────────────
const CHAVE_OCULTAS = 'cadastros.atendimento.contas.colunasOcultas'
const colunasOcultas = ref<string[]>([])
const ordem = useOrdemColunas(COLUNAS, { chave: 'cadastros.atendimento.contas.colunasOrdem' })
const colunasOrdenadas = ordem.lista
const cabecalhoDaColuna = ordem.cabecalho
const colunasVisiveis = computed(() => colunasOrdenadas.value.filter((c) => !colunasOcultas.value.includes(c.chave)))
onMounted(() => {
  try {
    const guardadas = (localStorage.getItem(CHAVE_OCULTAS) ?? '').split(',')
    colunasOcultas.value = guardadas.filter((chave) => COLUNAS.some((c) => c.chave === chave))
  } catch { /* navegador sem armazenamento: tudo à vista */ }
  watch(colunasOcultas, (v) => {
    try {
      localStorage.setItem(CHAVE_OCULTAS, v.join(','))
    } catch { /* vale só nesta visita */ }
  })
})

// ── busca e filtros ──────────────────────────────────────────────────────────
const busca = ref('')
const plataforma = ref('')
const caixa = ref('')
const plataformasDaTabela = computed(() => [...new Set(todas.value.map((c) => c.plataforma))]
  .filter(Boolean)
  .map((p) => ({ value: p, nome: nomePlataforma(p) }))
  .sort((a, b) => AZ.compare(a.nome, b.nome)))
const caixasDaTabela = computed(() => [...new Set(todas.value.map((c) => c.canal))]
  .filter(Boolean)
  .map((v) => ({ value: v, nome: canalLabel(v) }))
  .sort((a, b) => AZ.compare(a.nome, b.nome)))
// O "Filtrar" do Layout em todas as colunas: guarda as DESMARCADAS (tudo marcado = sem filtro).
const filtros = reactive<Record<string, string[]>>({})
const opcoes = computed(() => Object.fromEntries(
  COLUNAS.map((c) => [c.chave, opcoesDeNomes(todas.value.map((l) => textoDaCelula(l, c.chave)))]),
) as Record<string, OpcaoFiltro[]>)
function filtrar(coluna: string, desmarcados: string[]) {
  filtros[coluna] = desmarcados
}
const visiveis = computed(() => todas.value.filter((c) =>
  (!plataforma.value || c.plataforma === plataforma.value)
  && (!caixa.value || c.canal === caixa.value)
  && passaBusca([contaDe(c), c.integracao, nomePlataforma(c.plataforma)], busca.value)
  && COLUNAS.every((col) => passaCaixas(chaveNome(textoDaCelula(c, col.chave)), filtros[col.chave], opcoes.value[col.chave] ?? []))))

// ── seleção (a peça da M-550) com a lixeira desligada ────────────────────────
const selecao = useSelecaoLote<Canal>({
  itens: visiveis,
  idDe: (c) => c.id,
  nomeDe: (c) => [nomePlataforma(c.plataforma), contaDe(c), canalLabel(c.canal)].filter(Boolean).join(' · '),
  singular: 'conta',
  plural: 'contas',
  genero: 'a',
  limparAo: [busca, plataforma, caixa, () => JSON.stringify(filtros)],
  podeMarcar: true,
  excluir: {
    pode: false,
    dica: DICA_LIXEIRA,
    // Nunca chamada (pode: false): não há rota de apagar caixa.
    umPorUm: async () => { throw new Error(DICA_LIXEIRA) },
  },
})
function atualizar() {
  selecao.limpar()
  return carregar()
}

// ── Excel: o que está na tela (as linhas filtradas e as colunas visíveis) ─────
function baixarExcel() {
  const colunas = colunasVisiveis.value
  if (!colunas.length || !visiveis.value.length) return
  const linhas: string[][] = [
    colunas.map((c) => c.rotulo),
    ...visiveis.value.map((l) => colunas.map((c) => textoDaCelula(l, c.chave) || VAZIO)),
  ]
  const url = URL.createObjectURL(new Blob([csvDoExcel(linhas)], { type: 'text/csv;charset=utf-8' }))
  const a = document.createElement('a')
  a.href = url
  a.download = `cadastros-atendimento-contas-${isoToday()}.csv`
  a.click()
  URL.revokeObjectURL(url)
}

// ── editar a conta (clicar na linha) ─────────────────────────────────────────
const editando = ref<Canal | null>(null)
const salvando = ref(false)
const catEscolhidas = ref<string[]>([])
const oriEscolhidas = ref<string[]>([])
const agEscolhidas = ref<string[]>([])
function abrir(c: Canal) {
  editando.value = c
  catEscolhidas.value = [...(c.auto_categorias || [])]
  oriEscolhidas.value = [...(c.auto_orientacao || [])]
  agEscolhidas.value = [...(c.auto_agente || [])]
}
function fechar() {
  if (!salvando.value) editando.value = null
}
const nomeDaCaixa = (c: Canal) => [nomePlataforma(c.plataforma), contaDe(c) || VAZIO, canalLabel(c.canal)].join(' · ')
// Na ordem das constantes (a mesma que o backend grava). Uma categoria já liberada que o manual não
// tem mais continua na lista — só para poder ser desmarcada.
const liberaveis = computed(() => {
  const base = categoriasLiberaveis()
  return [...base, ...catEscolhidas.value.filter((c) => !base.includes(c))]
})
function alternar(lista: typeof catEscolhidas, v: string) {
  lista.value = lista.value.includes(v) ? lista.value.filter((x) => x !== v) : [...lista.value, v]
}
function trocar(c: Canal) {
  const i = canais.value.findIndex((x) => x.id === c.id)
  if (i >= 0) canais.value[i] = c
  if (editando.value?.id === c.id) editando.value = c
}
async function salvar(c: Canal, corpo: Record<string, unknown>, ok: string, otimista: Partial<Canal>) {
  salvando.value = true
  try {
    const r = comoObjeto<Canal>(await api<unknown>(`/api/atendimento/canais/${encodeURIComponent(c.id)}`, { method: 'PATCH', body: corpo }), 'canal')
    trocar(r ? { ...c, ...r } : { ...c, ...otimista })
    toasts.success(ok)
    return true
  } catch (e: any) {
    const er = erroDaApi(e, 'Não consegui salvar')
    toasts.error(er.texto, er.motivos)
    return false
  } finally {
    salvando.value = false
  }
}
async function mudarAgente(c: Canal, ev: Event) {
  const caixaEl = ev.target as HTMLInputElement
  const novo = caixaEl.checked
  const aviso = novo
    ? 'O agente (Claude) passa a escrever as sugestões desta caixa no lugar da IA de hoje. No Automático, ele só envia sozinho nos assuntos marcados para ELE — começa sem nenhum.'
    : 'Esta caixa volta para a IA de hoje. Os assuntos liberados para o agente saem junto.'
  if (!confirm(`${novo ? 'Ligar' : 'Desligar'} o agente (Claude) em ${nomeDaCaixa(c)}?\n\n${aviso}`)) {
    caixaEl.checked = !!c.agente
    return
  }
  const ok = await salvar(c, { agente: novo }, `${nomeDaCaixa(c)}: agente ${novo ? 'ativado' : 'desativado'}`,
    { agente: novo, auto_orientacao: novo ? c.auto_orientacao : [], auto_agente: novo ? c.auto_agente : [] })
  if (!ok) caixaEl.checked = !!c.agente
}
async function mudarContinuacao(c: Canal, ev: Event) {
  const caixaEl = ev.target as HTMLInputElement
  const novo = caixaEl.checked
  const aviso = novo
    ? 'O DaVinci passa a responder SOZINHO, EM PÚBLICO, os comentários que pedem a continuação do Reels de série, com o horário da parte seguinte. Só os comentários feitos a partir de agora.'
    : 'O DaVinci para de responder a continuação sozinho nesta caixa.'
  if (!confirm(`${novo ? 'Ligar' : 'Desligar'} a resposta automática da continuação em ${nomeDaCaixa(c)}?\n\n${aviso}`)) {
    caixaEl.checked = !!c.auto_continuacao_desde
    return
  }
  const ok = await salvar(c, { auto_continuacao: novo }, `${nomeDaCaixa(c)}: continuação ${novo ? 'ativada' : 'desativada'}`,
    { auto_continuacao_desde: novo ? new Date().toISOString() : null })
  if (!ok) caixaEl.checked = !!c.auto_continuacao_desde
}
function salvarCategorias(c: Canal) {
  return salvar(c, { auto_categorias: catEscolhidas.value }, 'Categorias que saem sozinhas salvas', { auto_categorias: [...catEscolhidas.value] })
}
function salvarOrientacao(c: Canal) {
  const escolhidos = ASSUNTOS_ORIENTACAO.filter((a) => oriEscolhidas.value.includes(a))
  return salvar(c, { auto_orientacao: escolhidos }, 'Assuntos de orientação salvos', { auto_orientacao: escolhidos })
}
function salvarDoAgente(c: Canal) {
  const escolhidos = (c.auto_categorias || []).filter((a) => agEscolhidas.value.includes(a) && !ASSUNTOS_SO_PESSOA_NO_AGENTE.includes(a))
  return salvar(c, { auto_agente: escolhidos }, 'Assuntos do agente salvos', { auto_agente: escolhidos })
}

await carregar()
</script>

<template>
  <div class="space-y-4 lg:-mb-[3px]">
    <!-- O topo de Cadastros: o título, as três fileiras (Cadastros › Atendimento › Contas) e a barra. -->
    <CadastrosTopo>
      <CadastrosSubAbas />
      <template #barra>
        <div class="relative min-w-[180px] max-w-xs flex-1" data-campo-busca>
          <Search class="pointer-events-none absolute left-2 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-muted-foreground" />
          <input
            v-model="busca"
            type="text"
            autocomplete="off"
            placeholder="Buscar conta…"
            aria-label="Buscar conta"
            class="h-7 w-full rounded border border-input bg-background py-0 pl-7 pr-2 text-sm"
          />
        </div>
        <select v-model="plataforma" class="h-7 rounded border border-input bg-background px-2 text-sm" aria-label="Plataforma" data-filtro="plataforma">
          <option value="">Plataforma</option>
          <option v-for="p in plataformasDaTabela" :key="p.value" :value="p.value">{{ p.nome }}</option>
        </select>
        <select v-model="caixa" class="h-7 rounded border border-input bg-background px-2 text-sm" aria-label="Caixa" data-filtro="caixa">
          <option value="">Caixa</option>
          <option v-for="c in caixasDaTabela" :key="c.value" :value="c.value">{{ c.nome }}</option>
        </select>
        <LayoutColunasMenu v-model:ocultas="colunasOcultas" :colunas="colunasOrdenadas" :filtros="filtros" :opcoes="opcoes" :ordem="ordem" @filtrar="filtrar" />
        <button type="button" class="btn btn-sm h-7 py-0" :disabled="!visiveis.length || !colunasVisiveis.length" title="Baixar o que está na tela (linhas filtradas e colunas visíveis)" data-acao="excel" @click="baixarExcel">
          <Download class="mr-1 h-4 w-4" /> Excel
        </button>
        <button type="button" class="btn btn-sm btn-primary h-7 py-0" :disabled="carregando" data-acao="atualizar" @click="atualizar">
          <RefreshCw class="mr-1 size-4" :class="{ 'animate-spin': carregando }" /> Atualizar
        </button>
        <!-- Desligado com a explicação (vira pergunta ao Eduardo): as caixas nascem sozinhas. -->
        <span class="inline-flex" :title="DICA_INCLUIR" data-incluir-desligado>
          <button type="button" class="btn btn-sm h-7 py-0" disabled data-acao="incluir">
            <Plus class="mr-1 h-4 w-4" /> Incluir
          </button>
        </span>
        <SelecaoLoteBarra :selecao="selecao" />
      </template>
    </CadastrosTopo>

    <div v-if="erro" class="rounded border border-destructive/50 bg-destructive/10 px-3 py-2 text-sm text-destructive flex items-center gap-2" role="alert">
      <AlertCircle class="h-4 w-4 shrink-0" /> {{ erro }}
      <button type="button" class="ml-2 text-xs underline" @click="atualizar">tentar de novo</button>
    </div>

    <!-- Tabela no padrão do tema (.tabela-padrao): as colunas centralizadas e com a mesma largura
         (table-fixed); rola por dentro a partir de 1024px (três fileiras: 100vh − 340px). Clicar na
         linha abre a conta (o Agente, só admin muda). -->
    <div class="rounded border-[0.75px] overflow-x-auto lg:overflow-auto lg:max-h-[max(240px,calc(100vh-340px))]" data-tabela-contas>
      <table class="tabela-padrao w-full min-w-[760px] table-fixed border-collapse">
        <colgroup>
          <col class="w-8" data-coluna="selecao" />
          <col v-for="c in colunasVisiveis" :key="c.chave" :data-coluna="c.chave" />
        </colgroup>
        <thead class="sticky top-0 z-10">
          <tr>
            <th class="h-[34px] w-8 px-2 py-[5px]" aria-label="Seleção" data-coluna="selecao"></th>
            <th
              v-for="c in colunasVisiveis"
              :key="c.chave"
              class="h-[34px] whitespace-nowrap px-2 py-[5px] text-center"
              v-bind="cabecalhoDaColuna(c.chave)"
            >{{ c.rotulo }}</th>
          </tr>
        </thead>
        <tbody>
          <tr v-if="!visiveis.length">
            <td :colspan="colunasVisiveis.length + 1" class="py-6 text-center text-muted-foreground">
              <template v-if="carregando && !lido"><Loader2 class="mr-1.5 inline size-4 animate-spin" />Carregando...</template>
              <template v-else-if="lido && !canais.length">Nenhuma caixa ainda — elas aparecem sozinhas na primeira leitura de cada integração.</template>
              <template v-else>Nenhuma linha</template>
            </td>
          </tr>
          <tr v-for="c in visiveis" :key="c.id" class="cursor-pointer" :data-linha="c.id" @click="abrir(c)">
            <td class="h-[34px] w-8 px-2 py-0 text-center" data-coluna="selecao" @click.stop>
              <SelecaoLoteCaixa :selecao="selecao" :item="c" />
            </td>
            <td
              v-for="col in colunasVisiveis"
              :key="col.chave"
              class="h-[34px] truncate whitespace-nowrap px-2 py-0 text-center tabular-nums"
              :data-celula="col.chave"
              :title="col.chave === 'erro' ? dicaDoErro(c, erroEmAberto(c), agora) || undefined : col.chave === 'conta' && c.integracao && c.integracao !== c.conta ? c.integracao : undefined"
            >{{ textoDaCelula(c, col.chave) || VAZIO }}</td>
          </tr>
        </tbody>
      </table>
    </div>

    <!-- A conta (clicar na linha): o Agente e, só para admin, os ajustes que moravam ao lado do Modo. -->
    <div v-if="editando" class="fixed inset-0 z-[60] flex items-center justify-center bg-black/60 p-4" data-janela-conta @click.self="fechar">
      <div class="max-h-[90vh] w-full max-w-lg space-y-3 overflow-y-auto rounded-lg border bg-background p-4 shadow-xl" role="dialog" aria-modal="true" :aria-label="nomeDaCaixa(editando)">
        <div class="flex items-center gap-2">
          <h3 class="text-base font-semibold">{{ nomeDaCaixa(editando) }}</h3>
          <button type="button" class="ml-auto text-muted-foreground hover:text-foreground" aria-label="fechar" :disabled="salvando" @click="fechar"><X class="size-4" /></button>
        </div>
        <dl class="grid grid-cols-[auto_1fr] gap-x-3 gap-y-1 text-sm">
          <dt class="text-muted-foreground">Última leitura</dt><dd>{{ horasDesde(editando.ultimo_ok_em, agora) || VAZIO }}</dd>
          <dt class="text-muted-foreground">Erro</dt><dd class="whitespace-pre-line" data-erro-da-conta>{{ dicaDoErro(editando, erroEmAberto(editando), agora) ? `${resumoDaCaixa(editando) || 'Nenhum em aberto'}\n${dicaDoErro(editando, erroEmAberto(editando), agora)}` : VAZIO }}</dd>
        </dl>

        <!-- Agente: só admin liga e desliga (a caixinha aparece com a chave Claude no servidor ou ligada). -->
        <div class="space-y-1 border-t pt-3" data-campo-agente>
          <div class="text-sm font-medium">Agente</div>
          <label v-if="editando.agente_disponivel || editando.agente" class="flex w-fit items-center gap-2 text-sm" :class="isAdmin ? 'cursor-pointer' : 'cursor-default opacity-70'" :title="isAdmin ? undefined : 'só administrador liga ou desliga o agente'">
            <input type="checkbox" :checked="!!editando.agente" :disabled="!isAdmin || salvando" aria-label="Agente (Claude)" @change="mudarAgente(editando, $event)" />
            {{ ativadoTexto(editando.agente) }}
          </label>
          <p v-else class="text-sm">{{ ativadoTexto(false) }} <span class="text-xs text-muted-foreground">(o agente não está disponível nesta caixa)</span></p>
        </div>

        <template v-if="isAdmin">
          <div v-if="editando.auto_continuacao_disponivel || editando.auto_continuacao_desde" class="space-y-1 border-t pt-3" data-campo-continuacao>
            <div class="text-sm font-medium">Responder continuação (Reels)</div>
            <label class="flex w-fit cursor-pointer items-center gap-2 text-sm">
              <input type="checkbox" :checked="!!editando.auto_continuacao_desde" :disabled="salvando" aria-label="Responder continuação sozinho" @change="mudarContinuacao(editando, $event)" />
              {{ ativadoTexto(!!editando.auto_continuacao_desde) }}
            </label>
          </div>
          <!-- Só nas caixas que estão no Automático (o modo não aparece mais, mas continua valendo). -->
          <template v-if="editando.modo === 'auto'">
            <div class="space-y-1 border-t pt-3" data-campo-categorias>
              <div class="text-sm font-medium">Categorias que a IA envia sozinha</div>
              <p class="text-xs text-muted-foreground">Troca, devolução, reembolso, defeito e reclamação nunca saem sozinhos.</p>
              <label v-for="cat in liberaveis" :key="cat" class="flex cursor-pointer items-center gap-2 text-xs">
                <input type="checkbox" :checked="catEscolhidas.includes(cat)" @change="alternar(catEscolhidas, cat)" /> {{ categoriaLabel(cat) }}
              </label>
              <button type="button" class="btn btn-sm h-7 py-0" :disabled="salvando" @click="salvarCategorias(editando)">Salvar categorias</button>
            </div>
            <template v-if="editando.agente && editando.agente_disponivel">
              <div class="space-y-1 border-t pt-3" data-campo-orientacao>
                <div class="text-sm font-medium">Orientação que o agente envia sozinho</div>
                <label v-for="a in ASSUNTOS_ORIENTACAO" :key="a" class="flex cursor-pointer items-center gap-2 text-xs">
                  <input type="checkbox" :checked="oriEscolhidas.includes(a)" @change="alternar(oriEscolhidas, a)" /> {{ orientacaoLabel(a) }}
                </label>
                <button type="button" class="btn btn-sm h-7 py-0" :disabled="salvando" @click="salvarOrientacao(editando)">Salvar orientação</button>
              </div>
              <div class="space-y-1 border-t pt-3" data-campo-assuntos-agente>
                <div class="text-sm font-medium">Categorias que o agente envia sozinho</div>
                <label v-for="cat in editando.auto_categorias || []" :key="cat" class="flex items-center gap-2 text-xs" :class="ASSUNTOS_SO_PESSOA_NO_AGENTE.includes(cat) ? 'cursor-default opacity-70' : 'cursor-pointer'">
                  <input type="checkbox" :checked="agEscolhidas.includes(cat) && !ASSUNTOS_SO_PESSOA_NO_AGENTE.includes(cat)" :disabled="ASSUNTOS_SO_PESSOA_NO_AGENTE.includes(cat)" @change="alternar(agEscolhidas, cat)" /> {{ categoriaLabel(cat) }}
                </label>
                <p v-if="!editando.auto_categorias?.length" class="text-xs text-muted-foreground">nenhuma categoria no automático</p>
                <button type="button" class="btn btn-sm h-7 py-0" :disabled="salvando" @click="salvarDoAgente(editando)">Salvar assuntos do agente</button>
              </div>
            </template>
          </template>
        </template>

        <div class="flex justify-end border-t pt-3">
          <button type="button" class="btn btn-sm h-7 py-0" :disabled="salvando" @click="fechar">Fechar</button>
        </div>
      </div>
    </div>
  </div>
</template>
