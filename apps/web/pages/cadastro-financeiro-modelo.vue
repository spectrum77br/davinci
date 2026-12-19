<script setup lang="ts">
// Cadastros › Financeiro › Cliente modelo e Fornecedor modelo (M-972, Prévia 171, 16/12/2026, pedido
// do dono com fotos aprovadas). Uma página para as duas subabas (/cadastros/financeiro-cliente-modelo
// e /cadastros/financeiro-fornecedor-modelo; o :aba diz qual). Cada Cliente e cada Fornecedor escolhe
// o seu modelo na janela dele (pages/cadastro-financeiro.vue). Começa vazio: o dono cadastra os nomes.
// Regras (servidor: routers/financeiro_agente_modelos.py, /api/financeiro/agente-modelos/{papel}):
//  - nome obrigatório, até 60, único no cadastro sem diferenciar maiúscula (o mesmo nome no Cliente e
//    no Fornecedor pode);
//  - a lixeira EXCLUI DE VEZ; o modelo usado por algum cliente/fornecedor é recusado pelo servidor, e a
//    janela mostra o uso antes ("em uso em 3 clientes").
// Quem vê e mexe: só administrador (a aba `adminOnly`, a página com o middleware `admin` e o servidor).
// Os botões ainda conferem o isAdmin (desligados com a dica) para quem deixa de ser administrador com a
// tela aberta.
// Formato dos cadastros simples (molde: Cadastros › Marketing › Tipos, M-789): barra Layout | Excel |
// Atualizar | + Incluir e, à direita, a peça da M-550 (Selecionar todos | lixeira | "3 clientes modelo
// · 0 selecionados"); caixinha na frente de cada linha, coluna Nome em A–Z; clicar na linha abre a
// janela.
// M-1103 (Financeiro passo 3, 18/12/2026, prévias 189/190): Cliente modelo e Fornecedor modelo viraram
// UM cadastro, o Parceiro modelo (/cadastros/financeiro-parceiro-modelo; os endereços de antes
// redirecionam, middleware financeiro-parceiro.global.ts), pelas rotas /api/financeiro/parceiro-modelos
// (M-1100: sem papel, nome único na tabela, com a Categoria sugerida). Colunas: Nome | Categoria
// sugerida ("Compras › IMPORTADO"; "—" sem). Janela: Nome * e Categoria sugerida (as categorias ATIVAS
// de Cadastros › Financeiro › Contas › Categoria, A–Z, opcional; a já gravada e depois desativada segue no
// campo). Excel: Nome | Categoria sugerida | Em uso, arquivo parceiro-modelo-AAAA-MM-DD.csv.
// M-1117 (Prévia 201, 19/12/2026, "o sistema terá categoria de contas e categoria de parceiros"): o Parceiro
// modelo virou a subaba Categoria de Cadastros › Financeiro › Parceiro (a quarta fileira: Categoria |
// Parceiro), no mesmo endereço. Só os nomes: a coluna "Nome" vira "Categoria" e "Categoria sugerida" vira
// "Categoria de contas sugerida" (também na janela, no Excel e na Ajuda); o contador "1 categoria · 0
// selecionadas"; o Excel categoria-de-parceiro-AAAA-MM-DD.csv; os avisos dizem "categoria de parceiro" onde
// diziam "modelo". Rota, tabela, chaves e permissão ficam; moldura de quatro fileiras (390px).
import { computed, ref } from 'vue'
import { AlertCircle, ChevronDown, Download, Loader2, Plus, RefreshCw, X } from 'lucide-vue-next'
import { PopoverContent, PopoverPortal, PopoverRoot, PopoverTrigger } from 'reka-ui'
import { numeroLote, rotaDeLote, useSelecaoLote } from '~/composables/useSelecaoLote'
import { isoToday } from '~/lib/date'
import {
  AVISO_LIXEIRA_MODELO, NOME_MODELO_MAX, PALAVRAS_MODELO, PARCEIRO, ROTULO_SUGERIDA, VAZIO, arquivoExcelModelo, csvModelos, msgErroModelo,
  opcoesDeCategoria, ordenarModelos, textoUsos,
  type Categoria, type Modelo,
} from '~/lib/financeiroAgentes'

definePageMeta({
  path: '/cadastros/financeiro-parceiro-modelo',
  middleware: ['admin'],
})

const palavras = PALAVRAS_MODELO
const quem = PARCEIRO
const ROTA = '/api/financeiro/parceiro-modelos'
const SO_ADMIN = 'Só administrador'
const AVISO_LIXEIRA = AVISO_LIXEIRA_MODELO

// A ajuda da tela (o "?" do topo).
useAjuda({
  titulo: 'Cadastros',
  conteudo: [
    {
      titulo: 'Como ler a tabela',
      itens: [
        { termo: palavras.titulo, texto: `as categorias de parceiro que cada ${quem.singular} de Cadastros › Financeiro › Parceiro › ${quem.titulo} pode ter, em A–Z.` },
        { termo: ROTULO_SUGERIDA, texto: 'a categoria de Cadastros › Financeiro › Contas › Categoria que a conta do parceiro desta categoria já traz preenchida. Opcional ("—" = sem).' },
        { termo: 'Editar', texto: `clique na linha. Muda o nome e a ${ROTULO_SUGERIDA} da categoria de parceiro em todos os ${quem.plural} dela.` },
      ],
    },
    {
      titulo: 'Barra de botões',
      itens: [
        { termo: 'Layout', texto: 'filtra as linhas pela Categoria (Marcar todas · Limpar). Com filtro ligado, o botão fica cheio.' },
        { termo: 'Excel', texto: `baixa todas as categorias de parceiro, com a ${ROTULO_SUGERIDA} e quantos ${quem.plural} usam cada uma.` },
        { termo: 'Atualizar', texto: 'busca a lista de novo (e limpa a seleção).' },
        { termo: '+ Incluir', texto: `categoria de parceiro nova, pelo nome (não pode repetir) e, se quiser, a ${ROTULO_SUGERIDA}.` },
        { termo: 'Lixeira', texto: `exclui de vez. Categoria usada por algum ${quem.singular} não sai: a janela diz quantos usam.` },
      ],
    },
  ],
})

const { api } = useApi()
const isAdmin = useIsAdmin()

const modelos = ref<Modelo[]>([])
// `lido` = a última leitura deu certo.
const lido = ref(false)
const carregando = ref(false)
const erro = ref<string | null>(null)

// M-1103: as categorias da lista da janela (Cadastros › Financeiro › Contas › Categoria). Se a leitura falhar,
// a lista fica só com "—" e a categoria que o modelo aberto já tem: a tabela continua.
const categorias = ref<Categoria[]>([])
async function carregarCategorias() {
  try {
    const r = await api<Categoria[]>('/api/financeiro/categorias')
    categorias.value = Array.isArray(r) ? r : []
  } catch { /* a lista fica como estava */ }
}

async function carregar() {
  carregando.value = true
  erro.value = null
  try {
    const r = await api<Modelo[]>(ROTA)
    modelos.value = ordenarModelos(Array.isArray(r) ? r : [])
    lido.value = true
  } catch (e: any) {
    lido.value = false
    erro.value = msgErroModelo(e)
  } finally {
    carregando.value = false
  }
}

// ── Layout ▾: o filtro por Nome ───────────────────────────────────────
// Guarda as desmarcadas (tudo marcado = sem filtro; modelo novo entra marcado). Só na tela.
const desmarcadas = ref<string[]>([])
// Os modelos já vêm em A–Z (carregar) e o nome não repete.
const opcoesNome = computed(() => [...new Set(modelos.value.map((m) => m.nome))])
const marcado = (nome: string) => !desmarcadas.value.includes(nome)
function alternarNome(nome: string, marcar: boolean) {
  const resto = desmarcadas.value.filter((n) => n !== nome)
  desmarcadas.value = marcar ? resto : [...resto, nome]
}
function marcarNomes(marcar: boolean) {
  desmarcadas.value = marcar ? [] : [...opcoesNome.value]
}
const filtroLigado = computed(() => opcoesNome.value.some((n) => !marcado(n)))
const visiveis = computed(() => modelos.value.filter((m) => marcado(m.nome)))
const textoVazio = computed(() => {
  if (carregando.value) return 'Carregando...'
  if (lido.value && modelos.value.length) return `Nenhuma ${palavras.singular} com este filtro.`
  return `Nenhuma ${palavras.singular}.`
})

// ── Seleção e lixeira (a peça da M-550) ───────────────────────────────
// Exclui de vez. A janela pergunta ao servidor antes (só conferir): o modelo sem uso mostra "sem uso";
// o usado, "em uso em 3 parceiros" — e o Excluir o recusa, com o motivo.
const rotaLote = rotaDeLote<Modelo>({ api, url: `${ROTA}/excluir-varios`, idDe: (m) => m.id })
function fraseLote(itens: Modelo[]): string {
  if (itens.length === 1) return `Excluir a ${palavras.singular} “${itens[0].nome}”?`
  return `Excluir as ${numeroLote(itens.length)} ${palavras.plural} marcadas?`
}
const selecao = useSelecaoLote<Modelo>({
  itens: visiveis,
  idDe: (m) => m.id,
  nomeDe: (m) => m.nome,
  singular: palavras.singular,
  plural: palavras.plural,
  genero: 'a',
  limparAo: [() => desmarcadas.value.join('\n')],
  excluir: {
    pode: isAdmin,
    dica: SO_ADMIN,
    detalhe: rotaLote.detalhe,
    lote: rotaLote.lote,
    frase: (itens) => fraseLote(itens),
  },
  aoTerminar: () => carregar(),
})
function atualizar() {
  selecao.limpar()
  carregarCategorias()
  return carregar()
}

// ── Excel ─────────────────────────────────────────────────────────────
// Todos os modelos (com ou sem filtro), em A–Z: Nome e Em uso.
function baixarExcel() {
  if (!modelos.value.length) return
  const blob = new Blob(['﻿' + csvModelos(modelos.value)], { type: 'text/csv;charset=utf-8' })
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = arquivoExcelModelo(isoToday())
  a.click()
  URL.revokeObjectURL(url)
}

// ── + Incluir e editar (a janela do nome e da Categoria sugerida) ────────
const cadAberto = ref(false)
const cadEditando = ref<Modelo | null>(null)
const cadNome = ref('')
// '' = "—" (sem categoria).
const cadCategoria = ref('')
const cadErro = ref<string | null>(null)
const cadSalvando = ref(false)
// As ativas em A–Z e a do modelo aberto, mesmo desativada depois.
const opcoesCategoria = computed(() => opcoesDeCategoria(categorias.value, cadEditando.value
  ? { id: cadEditando.value.categoria_id, nome: cadEditando.value.categoria_nome }
  : null))

function abrirCadastro(m: Modelo | null = null) {
  if (!isAdmin.value) return
  cadAberto.value = true
  cadEditando.value = m
  cadNome.value = m?.nome ?? ''
  cadCategoria.value = m?.categoria_id ?? ''
  cadErro.value = null
}
function fecharCadastro() {
  if (cadSalvando.value) return
  cadAberto.value = false
  cadEditando.value = null
}

async function salvarCadastro() {
  // O Enter no campo chega aqui mesmo com o Salvar desligado: sem isto, Enter duas vezes manda duas vezes.
  if (cadSalvando.value) return
  const nome = cadNome.value.trim()
  if (!nome) {
    cadErro.value = 'Digite a Categoria.'
    return
  }
  cadSalvando.value = true
  cadErro.value = null
  const categoria_id = cadCategoria.value || null
  try {
    if (cadEditando.value) {
      // O nome vai sempre; a categoria, só se mudou (a já gravada e desativada não é conferida de novo).
      const mudouCategoria = categoria_id !== (cadEditando.value.categoria_id ?? null)
      if (nome !== cadEditando.value.nome || mudouCategoria) {
        await api(`${ROTA}/${cadEditando.value.id}`, { method: 'PATCH', body: mudouCategoria ? { nome, categoria_id } : { nome } })
      }
    } else {
      await api(ROTA, { method: 'POST', body: { nome, categoria_id } })
    }
    cadSalvando.value = false
    fecharCadastro()
    await carregar()
  } catch (e: any) {
    cadErro.value = msgErroModelo(e)
  } finally {
    cadSalvando.value = false
  }
}

await Promise.all([carregar(), carregarCategorias()])
</script>

<template>
  <div class="space-y-4 lg:-mb-[3px]">
    <!-- O topo de Cadastros: o título, as quatro fileiras (Cadastros › Financeiro › Parceiro › Categoria) e a barra. -->
    <CadastrosTopo>
      <CadastrosSubAbas />
      <!-- Layout | Excel | Atualizar | + Incluir, da esquerda, como a Tipos. À direita, a peça da M-550
           (Selecionar todos | lixeira | "3 categorias · 0 selecionadas" ×), terminando na borda
           da tabela (48rem). -->
      <template #barra>
        <PopoverRoot>
          <PopoverTrigger as-child>
            <button
              type="button"
              class="btn btn-sm h-7 py-0"
              :class="{ 'border-primary bg-primary text-primary-foreground hover:bg-primary/90 hover:text-primary-foreground': filtroLigado }"
              :title="filtroLigado ? 'Filtrar as linhas pela Categoria (há filtro ligado)' : 'Filtrar as linhas pela Categoria'"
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
              <div class="w-64 min-w-0" data-filtro="nome">
                <div class="px-1 pb-1 text-[11px] font-semibold">Categoria</div>
                <div class="flex items-center gap-2 px-1 pb-1 text-[11px]">
                  <button type="button" class="text-primary hover:underline" data-acao="nome-marcar-todas" @click="marcarNomes(true)">Marcar todas</button>
                  <span class="text-muted-foreground">·</span>
                  <button type="button" class="text-primary hover:underline" data-acao="nome-limpar" @click="marcarNomes(false)">Limpar</button>
                </div>
                <div class="max-h-60 overflow-y-auto border-t pt-1">
                  <label
                    v-for="n in opcoesNome"
                    :key="n"
                    class="flex cursor-pointer items-center gap-2 rounded px-1 py-1 text-xs font-normal hover:bg-muted/50"
                    :title="n"
                  >
                    <input
                      type="checkbox"
                      class="size-4 shrink-0 accent-primary"
                      :checked="marcado(n)"
                      :data-valor="n"
                      @change="alternarNome(n, ($event.target as HTMLInputElement).checked)"
                    />
                    <span class="truncate">{{ n }}</span>
                  </label>
                </div>
              </div>
            </PopoverContent>
          </PopoverPortal>
        </PopoverRoot>
        <button
          type="button"
          class="btn btn-sm h-7 py-0"
          :disabled="!modelos.length"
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
        <SelecaoLoteBarra :selecao="selecao" class="mr-[max(0px,calc(100%_-_48rem))]">
          <template #janela>
            <p class="text-xs text-amber-800 dark:text-amber-300" data-aviso="de-vez">
              {{ AVISO_LIXEIRA }}
            </p>
          </template>
        </SelecaoLoteBarra>
      </template>
    </CadastrosTopo>

    <div v-if="erro" class="max-w-3xl rounded border border-destructive/50 bg-destructive/10 px-3 py-2 text-sm text-destructive flex items-center gap-2" role="alert">
      <AlertCircle class="h-4 w-4 shrink-0" /> {{ erro }}
    </div>

    <!-- O fim da lixeira: "2 excluídos" e, em vermelho, os recusados com o motivo. -->
    <SelecaoLoteResultado :selecao="selecao" class="max-w-3xl" />

    <!-- Tabela no padrão do tema (.tabela-padrao), uma moldura só, de 48rem. A partir de 1024px rola por
         dentro, com o cabeçalho preso. Na frente, a caixinha de seleção (32px, cabeçalho vazio); depois
         a Categoria, à esquerda, em A–Z. Clicar na linha (Tab até ela e Enter) abre a janela de editar.
         M-1117: quatro fileiras no topo, a moldura desconta 390px. -->
    <div class="rounded border-[0.75px] overflow-x-auto lg:overflow-auto lg:max-h-[max(240px,calc(100vh-390px))] max-w-3xl" data-tabela-modelos="parceiro">
      <table class="tabela-padrao w-full border-collapse">
        <colgroup>
          <col class="w-8" data-coluna="selecao" />
          <col data-coluna="nome" />
          <col data-coluna="categoria" />
        </colgroup>
        <thead class="sticky top-0 z-10">
          <tr>
            <th class="h-[34px] w-8 px-2 py-[5px]" aria-label="Seleção" data-coluna="selecao"></th>
            <th class="h-[34px] whitespace-nowrap px-2 py-[5px] text-left" data-coluna="nome">{{ palavras.titulo }}</th>
            <th class="h-[34px] whitespace-nowrap px-2 py-[5px] text-left" data-coluna="categoria">{{ ROTULO_SUGERIDA }}</th>
          </tr>
        </thead>
        <tbody>
          <tr v-if="!visiveis.length">
            <td colspan="3" class="py-6 text-center text-muted-foreground" data-vazio>
              <Loader2 v-if="carregando" class="inline h-4 w-4 animate-spin" />
              {{ textoVazio }}
            </td>
          </tr>
          <tr
            v-for="m in visiveis"
            :key="m.id"
            :class="{ 'cursor-pointer': isAdmin }"
            :tabindex="isAdmin ? 0 : undefined"
            :data-linha="m.nome"
            @click="abrirCadastro(m)"
            @keydown.enter.self="abrirCadastro(m)"
          >
            <td class="h-[34px] w-8 px-2 py-0 text-center" data-coluna="selecao" @click.stop>
              <SelecaoLoteCaixa :selecao="selecao" :item="m" />
            </td>
            <td class="h-[34px] whitespace-nowrap px-2 py-0 text-left" data-celula="nome">{{ m.nome }}</td>
            <td class="h-[34px] whitespace-nowrap px-2 py-0 text-left" data-celula="categoria">{{ m.categoria_nome || VAZIO }}</td>
          </tr>
        </tbody>
      </table>
    </div>

    <!-- + Incluir e editar: a Categoria (o nome, até 60 letras) e a Categoria de contas sugerida (opcional). -->
    <div
      v-if="cadAberto"
      class="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4"
      data-janela="cadastro"
      @click.self="fecharCadastro"
    >
      <div class="w-full max-w-sm rounded-lg border border-border bg-background p-4 shadow-xl space-y-3">
        <div class="flex items-center justify-between">
          <h3 class="font-semibold text-sm">{{ cadEditando ? `Editar ${palavras.singular}` : `Incluir ${palavras.singular}` }}</h3>
          <button class="p-1 hover:bg-muted rounded" title="Fechar" @click="fecharCadastro"><X class="h-4 w-4" /></button>
        </div>
        <div v-if="cadErro" class="rounded border border-destructive/50 bg-destructive/10 px-3 py-2 text-xs text-destructive flex items-center gap-2" data-aviso="erro">
          <AlertCircle class="h-3.5 w-3.5 shrink-0" /> {{ cadErro }}
        </div>
        <label class="block text-xs text-muted-foreground">
          {{ palavras.titulo }} *
          <input
            v-model="cadNome"
            type="text"
            :maxlength="NOME_MODELO_MAX"
            class="mt-1 w-full text-sm border rounded px-2 py-1 bg-background text-foreground"
            data-campo="cadastro-nome"
            @keydown.enter="salvarCadastro"
          />
        </label>
        <label class="block text-xs text-muted-foreground">
          {{ ROTULO_SUGERIDA }}
          <select v-model="cadCategoria" class="mt-1 w-full text-sm border rounded px-2 py-1 bg-background text-foreground" data-campo="cadastro-categoria">
            <option value="">{{ VAZIO }}</option>
            <option v-for="c in opcoesCategoria" :key="c.id" :value="c.id">{{ c.nome }}</option>
          </select>
        </label>
        <p v-if="cadEditando && cadEditando.usos" class="text-xs text-muted-foreground" data-aviso="uso">
          {{ textoUsos(cadEditando.usos) }} {{ cadEditando.usos === 1 ? 'usa' : 'usam' }} esta categoria: o nome novo aparece neles.
        </p>
        <div class="flex justify-end gap-2">
          <Button size="sm" variant="ghost" :disabled="cadSalvando" @click="fecharCadastro">Cancelar</Button>
          <Button size="sm" :disabled="cadSalvando" data-acao="salvar-cadastro" @click="salvarCadastro">
            <Loader2 v-if="cadSalvando" class="size-4 mr-1 animate-spin" /> Salvar
          </Button>
        </div>
      </div>
    </div>
  </div>
</template>
