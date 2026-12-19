<script setup lang="ts">
// Cadastros › Financeiro › Fornecedor e Cliente (M-726, Prévia 137, 10/12/2026, pedido do dono: "tem
// que criar cadastro dentro do financeiro para fornecedor e cliente"). Os dois são iguais; a sub-aba
// diz qual (/cadastros/financeiro-fornecedor e /cadastros/financeiro-cliente). É o "Agente" da Contas.
// - Colunas: caixinha, Nome, Tipo, CPF / CNPJ, Inscrição estadual, Endereço, E-mail, Telefone,
//   Contato. Vazio = "—". Linhas em A–Z pelo nome (o servidor já manda assim).
// - Barra (padrão dos cadastros simples): Layout (caixinha e Filtrar por coluna, a peça comum
//   components/LayoutColunasMenu.vue) | Atualizar | + Incluir e, à direita, Selecionar todos |
//   lixeira | "N fornecedores · N selecionados" (a peça da M-550). Mudar o Filtrar ou o Atualizar
//   limpam a seleção (nunca se exclui linha escondida).
// - Incluir/editar: Nome; Tipo (Pessoa jurídica ou Pessoa física); PJ: CNPJ (00.000.000/0000-00) e
//   Inscrição estadual (número ou "isento"); PF: só CPF (000.000.000-00); depois Endereço (um campo
//   só), E-mail, Telefone e Contato. O servidor confere os dígitos do CPF/CNPJ e não deixa repetir
//   nome nem documento.
// - M-747 (Prévia 142, Parte B, 11/12/2026): só no Fornecedor, 5 colunas depois das de hoje (Forma de
//   pagamento, Chave PIX, Banco, Agência, Conta; entram no Layout) e, na janela, o bloco "Dados de
//   pagamento": a Forma (lista: PIX ou Transferência); com PIX pede a Chave PIX, com Transferência
//   pede Banco, Agência e Conta — o campo que não vale fica desligado. Opcionais no cadastro: o
//   asterisco quer dizer "obrigatório para receber conta a pagar" (a nota do bloco).
// - Permissão: só administrador (decisão do Eduardo, 10/12/2026), como a Contas — a aba, a página
//   (middleware `admin`) e o servidor. Os botões ainda conferem o isAdmin (desligados com a dica)
//   para quem deixa de ser administrador com a tela aberta.
// - M-972 (Prévia 171, 16/12/2026): a coluna "Cliente modelo" / "Fornecedor modelo" logo depois do
//   Nome (o nome do modelo; vazio "—"; entra no Layout: quem já guardou ordem ou ocultas a vê à vista,
//   depois do Nome) e, na janela, o campo do modelo abaixo do Nome: a lista com "—" (sem modelo, grava
//   null) e os modelos do cadastro em A–Z, lidos ao abrir a página (e no Atualizar). Vai no POST e,
//   no PATCH, só se mudou. Os modelos se cadastram na subaba ao lado (cadastro-financeiro-modelo.vue).
// - M-986 (16/12/2026, pedido do dono: "Todos os fornecedores e clientes devem ser criados com letras
//   minúsculas"): o Nome da janela vira minúscula enquanto se digita (o cursor fica no lugar), com a
//   dica "Fica em letras minúsculas."; o servidor também grava assim (M-985).
// - M-1103 (Financeiro passo 3, 18/12/2026, prévias 189/190): Fornecedor e Cliente viraram UM cadastro,
//   o Parceiro (/cadastros/financeiro-parceiro; os endereços de antes redirecionam, middleware
//   financeiro-parceiro.global.ts), lido de GET /api/financeiro/parceiros (M-1099, sem papel). 18
//   colunas para todos: Nome | Parceiro modelo | Tipo | CPF / CNPJ | Inscrição estadual | Endereço |
//   E-mail | Telefone | Contato | Forma de pagamento | Chave PIX | Banco | Agência | Conta | Empresa do
//   grupo ("Não" sem) | A pagar | A receber (a soma das contas em aberto, só leitura, 0.000,00; "—" sem
//   conta) | Ativo (Sim/Não). Contador "16 parceiros · 0 selecionados". Janela: Nome *, Parceiro
//   modelo, Tipo, CNPJ + IE ou CPF, Endereço, E-mail, Telefone, Contato, Empresa do grupo (lista de
//   Cadastros › Empresas, "—" = nenhuma), Ativo (caixinha, marcada ao incluir) e os Dados de pagamento
//   para TODOS ("Sem estes dados o parceiro não recebe conta a pagar"). A empresa ou o modelo que o
//   parceiro aberto já tem e não veio na lista continua no campo.
import { computed, onMounted, reactive, ref, watch } from 'vue'
import { AlertCircle, Loader2, Plus, RefreshCw, X } from 'lucide-vue-next'
import { caixasLigado, chaveNome, opcoesDeNomes, passaCaixas, type OpcaoFiltro } from '~/lib/importacaoFiltros'
import { useOrdemColunas } from '~/composables/useOrdemColunas'
import { rotaDeLote, useSelecaoLote } from '~/composables/useSelecaoLote'
import {
  FORMAS, NOTA_PAGAMENTO, PARCEIRO, ROTULO_MODELO, TIPOS, VAZIO, camposDo, colunasDoParceiro, formularioDe, formularioVazio,
  mascaraDocumento, mudancas, ordenarEmpresas, ordenarModelos, textoDaColuna,
  type Agente, type ChaveColuna, type Empresa, type Formulario, type Modelo,
} from '~/lib/financeiroAgentes'

definePageMeta({
  path: '/cadastros/financeiro-parceiro',
  middleware: ['admin'],
})

const { api } = useApi()
const isAdmin = useIsAdmin()

const palavras = PARCEIRO
const rota = '/api/financeiro/parceiros'
// As 18 colunas do Parceiro (M-1103: as mesmas para todos).
const COLUNAS = colunasDoParceiro()
// M-972/M-1103: "Parceiro modelo" (o campo da janela) e a lista dos modelos.
const rotuloDoModelo = ROTULO_MODELO
const rotaModelos = '/api/financeiro/parceiro-modelos'
// As colunas de valor (à direita, como a Contas).
const NUMERICAS: ReadonlyArray<ChaveColuna> = ['a_pagar', 'a_receber']

const agentes = ref<Agente[]>([])
const carregando = ref(false)
const erro = ref<string | null>(null)

function msgErro(e: any): string {
  const d = e?.data?.detail
  if (d && typeof d === 'object' && d.mensagem) return d.mensagem
  if (Array.isArray(d)) return d.map((x: any) => x?.msg).filter(Boolean).join(' ') || 'Dados inválidos.'
  if (typeof d === 'string') return d
  return d?.code || e?.message || 'erro'
}

let leitura = 0
// M-972: os modelos do cadastro (a lista do campo da janela). Se a leitura falhar, a lista fica só
// com "—" e o modelo que o cadastro aberto já tem (opcoesModelo): a tabela continua.
const modelos = ref<Modelo[]>([])
async function carregarModelos() {
  try {
    const r = await api<Modelo[]>(rotaModelos)
    modelos.value = ordenarModelos(Array.isArray(r) ? r : [])
  } catch { /* a lista fica como estava */ }
}

// M-1103: a Empresa do grupo (Cadastros › Empresas, A–Z pelo apelido). Se a leitura falhar, a lista
// fica só com "—" e a empresa que o parceiro aberto já tem (opcoesEmpresa): a tabela continua.
const empresas = ref<Empresa[]>([])
async function carregarEmpresas() {
  try {
    const r = await api<Empresa[]>('/api/companies')
    empresas.value = ordenarEmpresas((Array.isArray(r) ? r : []).map((e) => ({ id: e.id, apelido: e.apelido })))
  } catch { /* a lista fica como estava */ }
}

async function carregar() {
  const atual = ++leitura
  carregando.value = true
  erro.value = null
  try {
    const lista = await api<Agente[]>(rota)
    if (atual === leitura) agentes.value = lista
  } catch (e) {
    if (atual === leitura) erro.value = msgErro(e)
  } finally {
    if (atual === leitura) carregando.value = false
  }
}

// ── Layout ▾: colunas à vista, ordem e Filtrar ─────────────────────────
const ordem = useOrdemColunas(COLUNAS, { chave: 'cadastroFinanceiro.colunasOrdem' })
const colunasOrdenadas = ordem.lista
const colunasOcultas = ref<string[]>([])
const CHAVE_OCULTAS = 'cadastroFinanceiro.colunasOcultas'
onMounted(() => {
  try {
    const guardadas = (localStorage.getItem(CHAVE_OCULTAS) ?? '').split(',')
    colunasOcultas.value = guardadas.filter((chave) => COLUNAS.some((c) => c.chave === chave))
  } catch { /* sem armazenamento: tudo à vista */ }
  watch(colunasOcultas, (v) => {
    try { localStorage.setItem(CHAVE_OCULTAS, v.join(',')) } catch { /* só nesta visita */ }
  })
})
const colunasVisiveis = computed(() => colunasOrdenadas.value.filter((c) => !colunasOcultas.value.includes(c.chave)))

// O Filtrar guarda as caixas DESMARCADAS de cada coluna (tudo marcado = sem filtro).
const filtros = reactive<Record<string, string[]>>({})
const opcoes = computed(() => Object.fromEntries(
  COLUNAS.map((c) => [c.chave, opcoesDeNomes(agentes.value.map((a) => textoDaColuna(a, c.chave)))]),
) as Record<string, OpcaoFiltro[]>)
function filtrar(coluna: string, desmarcados: string[]) {
  filtros[coluna] = desmarcados
}
const visiveis = computed(() => agentes.value.filter((a) => COLUNAS.every((c) =>
  passaCaixas(chaveNome(textoDaColuna(a, c.chave)), filtros[c.chave], opcoes.value[c.chave]))))
const algumFiltro = computed(() => COLUNAS.some((c) => caixasLigado(filtros[c.chave], opcoes.value[c.chave])))

function celula(a: Agente, chave: ChaveColuna): string {
  return textoDaColuna(a, chave) || VAZIO
}

// ── Selecionar e excluir vários (a peça da M-550) ──────────────────────
const rotaLote = rotaDeLote<Agente>({ api, url: `${rota}/excluir-varios`, idDe: (a) => a.id })
const selecao = useSelecaoLote<Agente>({
  itens: visiveis,
  idDe: (a) => a.id,
  nomeDe: (a) => a.nome,
  singular: palavras.singular,
  plural: palavras.plural,
  genero: 'o',
  limparAo: [() => JSON.stringify(filtros)],
  excluir: {
    pode: isAdmin,
    dica: 'Só administrador',
    detalhe: rotaLote.detalhe,
    lote: rotaLote.lote,
  },
  aoTerminar: () => carregar(),
})

function atualizar() {
  selecao.limpar()
  carregarModelos()
  carregarEmpresas()
  return carregar()
}

// ── Incluir / editar ──────────────────────────────────────────────────
const janela = ref(false)
const editando = ref<Agente | null>(null)
const form = ref<Formulario>(formularioVazio())
const salvando = ref(false)
const erroJanela = ref<string | null>(null)
// A lista do campo do modelo: os do cadastro em A–Z e, se o cadastro aberto tem um que não veio na
// lista (a leitura falhou ou ele saiu agora), esse também, para não sumir do campo.
const opcoesModelo = computed<Modelo[]>(() => {
  const a = editando.value
  if (a?.modelo_id && !modelos.value.some((m) => m.id === a.modelo_id)) {
    return ordenarModelos([...modelos.value, { id: a.modelo_id, nome: a.modelo_nome || a.modelo_id }])
  }
  return modelos.value
})
// O mesmo para a Empresa do grupo.
const opcoesEmpresa = computed<Empresa[]>(() => {
  const a = editando.value
  if (a?.company_id && !empresas.value.some((e) => e.id === a.company_id)) {
    return ordenarEmpresas([...empresas.value, { id: a.company_id, apelido: a.empresa_nome || a.company_id }])
  }
  return empresas.value
})

function abrir(a: Agente | null) {
  if (!isAdmin.value) return
  editando.value = a
  form.value = a ? formularioDe(a) : formularioVazio()
  erroJanela.value = null
  janela.value = true
}
function fechar() {
  if (!salvando.value) janela.value = false
}
function escolherTipo(tipo: Formulario['tipo_pessoa']) {
  if (form.value.tipo_pessoa === tipo) return
  form.value.tipo_pessoa = tipo
  // O documento muda de tipo: começa vazio (CNPJ não vira CPF).
  form.value.documento = ''
}
// M-747: a Forma da lista ('' = sem forma; os campos do pagamento ficam desligados).
function escolherForma(e: Event) {
  const valor = (e.target as HTMLSelectElement).value
  form.value.forma_pagamento = valor === 'pix' || valor === 'transferencia' ? valor : null
}
function digitarDocumento(e: Event) {
  const alvo = e.target as HTMLInputElement
  form.value.documento = mascaraDocumento(alvo.value, form.value.tipo_pessoa)
  alvo.value = form.value.documento
}
// M-986: o Nome vira minúscula enquanto se digita, com o cursor no mesmo lugar.
function digitarNome(e: Event) {
  const alvo = e.target as HTMLInputElement
  const ini = alvo.selectionStart
  const fim = alvo.selectionEnd
  form.value.nome = alvo.value.toLowerCase()
  alvo.value = form.value.nome
  if (ini !== null && fim !== null) alvo.setSelectionRange(ini, fim)
}

async function salvar() {
  if (salvando.value) return
  const campos = camposDo(form.value)
  if (!campos.nome) {
    erroJanela.value = 'Digite o nome.'
    return
  }
  salvando.value = true
  erroJanela.value = null
  try {
    if (editando.value) {
      const mudou = mudancas(camposDo(formularioDe(editando.value)), campos)
      if (Object.keys(mudou).length) await api(`${rota}/${editando.value.id}`, { method: 'PATCH', body: mudou })
    } else {
      await api(rota, { method: 'POST', body: campos })
    }
    janela.value = false
    await carregar()
  } catch (e) {
    erroJanela.value = msgErro(e)
  } finally {
    salvando.value = false
  }
}

await Promise.all([carregar(), carregarModelos(), carregarEmpresas()])
</script>

<template>
  <div class="space-y-4 lg:-mb-[3px]">
    <CadastrosTopo>
      <CadastrosSubAbas />
      <template #barra>
        <LayoutColunasMenu
          v-model:ocultas="colunasOcultas"
          :colunas="colunasOrdenadas"
          :filtros="filtros"
          :opcoes="opcoes"
          :ordem="ordem"
          @filtrar="filtrar"
        />
        <button class="btn btn-sm btn-primary h-7 py-0" :disabled="carregando" data-acao="atualizar" @click="atualizar">
          <RefreshCw class="size-4 mr-1" :class="{ 'animate-spin': carregando }" /> Atualizar
        </button>
        <button
          type="button"
          class="btn btn-sm h-7 py-0"
          :disabled="!isAdmin"
          :title="isAdmin ? undefined : 'Só administrador'"
          data-acao="incluir"
          @click="abrir(null)"
        >
          <Plus class="size-4 mr-1" /> Incluir
        </button>
        <SelecaoLoteBarra :selecao="selecao" class="ml-auto" />
      </template>
    </CadastrosTopo>

    <div v-if="erro" class="rounded border border-destructive/50 bg-destructive/10 px-3 py-2 text-sm text-destructive flex items-center gap-2" role="alert">
      <AlertCircle class="h-4 w-4" /> {{ erro }}
    </div>

    <SelecaoLoteResultado :selecao="selecao" />

    <!-- Moldura de quatro fileiras (CadastrosTopo; M-1117: a subaba Parceiro de Financeiro › Parceiro): rola por
         dentro a partir de 1024px. -->
    <div class="rounded border-[0.75px] overflow-x-auto lg:overflow-auto lg:max-h-[max(240px,calc(100vh-390px))]">
      <table class="tabela-padrao w-full text-sm border-collapse min-w-[1840px]" data-tabela-financeiro="parceiro">
        <thead class="sticky top-0 z-10">
          <tr>
            <th class="w-8 px-2 py-2" aria-label="Seleção" data-coluna="selecao"></th>
            <th
              v-for="c in colunasVisiveis"
              :key="c.chave"
              class="px-2 py-2 whitespace-nowrap"
              :class="{ 'text-left': c.chave === 'nome' || c.chave === 'endereco', 'text-right': NUMERICAS.includes(c.chave) }"
              v-bind="ordem.cabecalho(c.chave)"
            >{{ c.rotulo }}</th>
          </tr>
        </thead>
        <tbody>
          <tr v-if="carregando && !agentes.length">
            <td :colspan="colunasVisiveis.length + 1" class="text-center py-6 text-xs text-muted-foreground">
              <Loader2 class="inline h-4 w-4 animate-spin" /> carregando…
            </td>
          </tr>
          <tr v-else-if="!visiveis.length">
            <td :colspan="colunasVisiveis.length + 1" class="text-center py-6 text-xs text-muted-foreground" data-vazio>
              {{ algumFiltro ? `Nenhum ${palavras.singular} com este filtro.` : `Nenhum ${palavras.singular}.` }}
            </td>
          </tr>
          <tr
            v-for="a in visiveis"
            :key="a.id"
            class="h-8"
            :class="{ 'cursor-pointer': isAdmin }"
            :tabindex="isAdmin ? 0 : undefined"
            :data-agente="a.nome"
            @click="abrir(a)"
            @keydown.enter.self="abrir(a)"
          >
            <td class="px-2 py-1 text-center" data-coluna="selecao" @click.stop>
              <SelecaoLoteCaixa :selecao="selecao" :item="a" />
            </td>
            <td
              v-for="c in colunasVisiveis"
              :key="c.chave"
              class="px-2 py-1"
              :class="c.chave === 'nome' || c.chave === 'endereco' ? 'text-left' : NUMERICAS.includes(c.chave) ? 'whitespace-nowrap text-right tabular-nums' : 'whitespace-nowrap'"
              :data-coluna="c.chave"
            >{{ celula(a, c.chave) }}</td>
          </tr>
        </tbody>
      </table>
    </div>

    <!-- Incluir / editar -->
    <div
      v-if="janela"
      class="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4"
      data-janela="agente"
      @click.self="fechar"
    >
      <form class="w-full max-w-md max-h-[calc(100vh-2rem)] overflow-y-auto rounded-lg border border-border bg-background p-4 shadow-xl space-y-3" @submit.prevent="salvar">
        <div class="flex items-center justify-between">
          <h3 class="font-semibold text-sm">{{ editando ? `Editar ${palavras.singular}` : `Incluir ${palavras.singular}` }}</h3>
          <button type="button" class="p-1 hover:bg-muted rounded" title="Fechar" @click="fechar"><X class="h-4 w-4" /></button>
        </div>
        <div v-if="erroJanela" class="rounded border border-destructive/50 bg-destructive/10 px-3 py-2 text-xs text-destructive flex items-center gap-2" role="alert">
          <AlertCircle class="h-3.5 w-3.5 shrink-0" /> {{ erroJanela }}
        </div>
        <label class="block text-xs text-muted-foreground">
          Nome *
          <input :value="form.nome.toLowerCase()" type="text" maxlength="120" class="mt-1 w-full text-sm border rounded px-2 py-1 bg-background text-foreground" data-campo="nome" @input="digitarNome" />
          <span class="mt-1 block text-[11px] text-muted-foreground" data-nota-nome>Fica em letras minúsculas.</span>
        </label>
        <!-- M-972: o modelo, logo abaixo do Nome. "—" = sem modelo. M-1117: o campo se chama Categoria (a categoria
             de parceiro, da subaba Categoria). -->
        <label class="block text-xs text-muted-foreground">
          {{ rotuloDoModelo }}
          <select v-model="form.modelo_id" class="mt-1 w-full text-sm border rounded px-2 py-1 bg-background text-foreground" data-campo="modelo_id">
            <option value="">{{ VAZIO }}</option>
            <option v-for="m in opcoesModelo" :key="m.id" :value="m.id">{{ m.nome }}</option>
          </select>
        </label>
        <fieldset class="text-xs text-muted-foreground">
          <legend>Tipo</legend>
          <div class="mt-1 flex gap-4 text-sm text-foreground">
            <label v-for="t in TIPOS" :key="t.valor" class="flex items-center gap-1.5 cursor-pointer">
              <input
                type="radio"
                name="tipo-pessoa"
                class="accent-primary"
                :value="t.valor"
                :checked="form.tipo_pessoa === t.valor"
                :data-tipo="t.valor"
                @change="escolherTipo(t.valor)"
              />
              {{ t.rotulo }}
            </label>
          </div>
        </fieldset>
        <div v-if="form.tipo_pessoa === 'PJ'" class="grid grid-cols-2 gap-2">
          <label class="block text-xs text-muted-foreground">
            CNPJ
            <input :value="form.documento" type="text" inputmode="text" placeholder="00.000.000/0000-00" class="mt-1 w-full text-sm border rounded px-2 py-1 bg-background text-foreground" data-campo="documento" @input="digitarDocumento" />
          </label>
          <label class="block text-xs text-muted-foreground">
            Inscrição estadual
            <input v-model="form.inscricao_estadual" type="text" maxlength="30" placeholder="número ou isento" class="mt-1 w-full text-sm border rounded px-2 py-1 bg-background text-foreground" data-campo="inscricao_estadual" />
          </label>
        </div>
        <label v-else-if="form.tipo_pessoa === 'PF'" class="block text-xs text-muted-foreground">
          CPF
          <input :value="form.documento" type="text" inputmode="numeric" placeholder="000.000.000-00" class="mt-1 w-full text-sm border rounded px-2 py-1 bg-background text-foreground" data-campo="documento" @input="digitarDocumento" />
        </label>
        <label class="block text-xs text-muted-foreground">
          Endereço
          <input v-model="form.endereco" type="text" maxlength="300" placeholder="rua, número, bairro, cidade - UF, CEP" class="mt-1 w-full text-sm border rounded px-2 py-1 bg-background text-foreground" data-campo="endereco" />
        </label>
        <div class="grid grid-cols-2 gap-2">
          <label class="block text-xs text-muted-foreground">
            E-mail
            <input v-model="form.email" type="email" maxlength="200" class="mt-1 w-full text-sm border rounded px-2 py-1 bg-background text-foreground" data-campo="email" />
          </label>
          <label class="block text-xs text-muted-foreground">
            Telefone
            <input v-model="form.telefone" type="tel" maxlength="40" class="mt-1 w-full text-sm border rounded px-2 py-1 bg-background text-foreground" data-campo="telefone" />
          </label>
        </div>
        <label class="block text-xs text-muted-foreground">
          Contato
          <input v-model="form.contato" type="text" maxlength="120" placeholder="nome de quem atende" class="mt-1 w-full text-sm border rounded px-2 py-1 bg-background text-foreground" data-campo="contato" />
        </label>
        <!-- M-1103: a Empresa do grupo ("—" = nenhuma) e o Ativo (marcado ao incluir; o inativo some das
             listas de escolha das outras telas, e o que já aponta para ele continua). -->
        <div class="grid grid-cols-2 gap-2 items-end">
          <label class="block text-xs text-muted-foreground">
            Empresa do grupo
            <select v-model="form.company_id" class="mt-1 w-full text-sm border rounded px-2 py-1 bg-background text-foreground" data-campo="company_id">
              <option value="">{{ VAZIO }}</option>
              <option v-for="e in opcoesEmpresa" :key="e.id" :value="e.id">{{ e.apelido }}</option>
            </select>
          </label>
          <label class="flex items-center gap-1.5 pb-1 text-sm text-foreground cursor-pointer">
            <input v-model="form.ativo" type="checkbox" class="size-4 accent-primary" data-campo="ativo" />
            Ativo
          </label>
        </div>
        <!-- M-747: os dados de pagamento (M-1103: para TODOS). Opcionais aqui; o asterisco = "obrigatório
             para receber conta a pagar". O campo que não vale na Forma escolhida fica desligado. -->
        <fieldset class="rounded border border-border p-2 space-y-2" data-bloco="pagamento">
          <legend class="px-1 text-xs font-semibold text-foreground">Dados de pagamento</legend>
          <label class="block text-xs text-muted-foreground">
            Forma de pagamento *
            <select
              class="mt-1 w-full text-sm border rounded px-2 py-1 bg-background text-foreground"
              :value="form.forma_pagamento ?? ''"
              data-campo="forma_pagamento"
              @change="escolherForma"
            >
              <option value="">—</option>
              <option v-for="f in FORMAS" :key="f.valor" :value="f.valor">{{ f.rotulo }}</option>
            </select>
          </label>
          <label class="block text-xs text-muted-foreground">
            Chave PIX *
            <input v-model="form.chave_pix" type="text" maxlength="140" :disabled="form.forma_pagamento !== 'pix'" class="mt-1 w-full text-sm border rounded px-2 py-1 bg-background text-foreground disabled:opacity-50 disabled:cursor-not-allowed" data-campo="chave_pix" />
          </label>
          <div class="grid grid-cols-3 gap-2">
            <label class="block text-xs text-muted-foreground">
              Banco *
              <input v-model="form.banco" type="text" maxlength="80" :disabled="form.forma_pagamento !== 'transferencia'" class="mt-1 w-full text-sm border rounded px-2 py-1 bg-background text-foreground disabled:opacity-50 disabled:cursor-not-allowed" data-campo="banco" />
            </label>
            <label class="block text-xs text-muted-foreground">
              Agência *
              <input v-model="form.agencia" type="text" maxlength="20" :disabled="form.forma_pagamento !== 'transferencia'" class="mt-1 w-full text-sm border rounded px-2 py-1 bg-background text-foreground disabled:opacity-50 disabled:cursor-not-allowed" data-campo="agencia" />
            </label>
            <label class="block text-xs text-muted-foreground">
              Conta *
              <input v-model="form.conta" type="text" maxlength="30" :disabled="form.forma_pagamento !== 'transferencia'" class="mt-1 w-full text-sm border rounded px-2 py-1 bg-background text-foreground disabled:opacity-50 disabled:cursor-not-allowed" data-campo="conta" />
            </label>
          </div>
          <p class="text-[11px] text-muted-foreground" data-nota-pagamento>{{ NOTA_PAGAMENTO }}</p>
        </fieldset>
        <div class="flex justify-end gap-2">
          <Button type="button" size="sm" variant="ghost" :disabled="salvando" @click="fechar">Cancelar</Button>
          <Button type="submit" size="sm" :disabled="salvando" data-acao="salvar">
            <Loader2 v-if="salvando" class="size-4 mr-1 animate-spin" /> Salvar
          </Button>
        </div>
      </form>
    </div>
  </div>
</template>
