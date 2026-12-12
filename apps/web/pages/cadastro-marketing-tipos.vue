<script setup lang="ts">
// Cadastros › Marketing › Tipos (M-789, Prévia 145, 11/12/2026, pedido do dono: "crie um cadastro de
// tipos: domínio, servidor, ia"). O Tipo de cada insumo (Cadastros › Marketing › Insumos). Começa com
// Domínio, IA e Servidor (migration 0620).
// Regras (servidor: routers/marketing_insumos.py, /api/marketing-tipos):
//  - nome obrigatório, até 60, único sem diferenciar maiúscula;
//  - a lixeira EXCLUI DE VEZ (não desliga, diferente da Redes sociais); o tipo usado por algum insumo
//    é recusado pelo servidor, e a janela mostra a recusa antes ("2 insumos usam este tipo.").
// Quem vê e mexe: só administrador (a aba `adminOnly`, a página com o middleware `admin` e o servidor).
// Os botões ainda conferem o isAdmin (desligados com a dica) para quem deixa de ser administrador com a
// tela aberta.
// Formato dos cadastros simples (molde: Cadastros › Marketing › Redes sociais): barra Layout | Excel |
// Atualizar | + Incluir e, à direita, a peça da M-550 (Selecionar todos | lixeira | "3 tipos · 0
// selecionados"); caixinha na frente de cada linha, coluna Nome em A–Z; clicar na linha abre a janela.
import { computed, ref } from 'vue'
import { AlertCircle, ChevronDown, Download, Loader2, Plus, RefreshCw, X } from 'lucide-vue-next'
import { PopoverContent, PopoverPortal, PopoverRoot, PopoverTrigger } from 'reka-ui'
import { numeroLote, rotaDeLote, useSelecaoLote } from '~/composables/useSelecaoLote'
import { isoToday } from '~/lib/date'
import { NOME_TIPO_MAX, csvTipos, msgErro, ordenarTipos, type Tipo } from '~/lib/marketingInsumos'

definePageMeta({
  path: '/cadastros/marketing-tipos',
  middleware: ['admin'],
})

// A ajuda da tela (o "?" do topo).
useAjuda({
  titulo: 'Cadastros',
  conteudo: [
    {
      titulo: 'Como ler a tabela',
      itens: [
        { termo: 'Tipos', texto: 'o Tipo de cada insumo de Cadastros › Marketing › Insumos (Domínio, IA, Servidor…), em A–Z.' },
        { termo: 'Editar', texto: 'clique na linha. Muda o nome do tipo em todos os insumos dele.' },
      ],
    },
    {
      titulo: 'Barra de botões',
      itens: [
        { termo: 'Layout', texto: 'filtra as linhas pelo Nome (Marcar todas · Limpar). Com filtro ligado, o botão fica cheio.' },
        { termo: 'Excel', texto: 'baixa todos os tipos.' },
        { termo: 'Atualizar', texto: 'busca a lista de novo (e limpa a seleção).' },
        { termo: '+ Incluir', texto: 'tipo novo, pelo nome (não pode repetir).' },
        { termo: 'Lixeira', texto: 'exclui de vez. Tipo usado por algum insumo não sai: a janela diz quantos insumos usam.' },
      ],
    },
  ],
})

const ROTA = '/api/marketing-tipos'
const SO_ADMIN = 'Só administrador'

const { api } = useApi()
const isAdmin = useIsAdmin()

const tipos = ref<Tipo[]>([])
// `lido` = a última leitura deu certo.
const lido = ref(false)
const carregando = ref(false)
const erro = ref<string | null>(null)

async function carregar() {
  carregando.value = true
  erro.value = null
  try {
    const r = await api<Tipo[]>(ROTA)
    tipos.value = ordenarTipos(Array.isArray(r) ? r : [])
    lido.value = true
  } catch (e: any) {
    lido.value = false
    erro.value = msgErro(e)
  } finally {
    carregando.value = false
  }
}

// ── Layout ▾: o filtro por Nome ───────────────────────────────────────
// Guarda as desmarcadas (tudo marcado = sem filtro; tipo novo entra marcado). Só na tela.
const desmarcadas = ref<string[]>([])
// Os tipos já vêm em A–Z (carregar) e o nome não repete.
const opcoesNome = computed(() => [...new Set(tipos.value.map((t) => t.nome))])
const marcado = (nome: string) => !desmarcadas.value.includes(nome)
function alternarNome(nome: string, marcar: boolean) {
  const resto = desmarcadas.value.filter((n) => n !== nome)
  desmarcadas.value = marcar ? resto : [...resto, nome]
}
function marcarNomes(marcar: boolean) {
  desmarcadas.value = marcar ? [] : [...opcoesNome.value]
}
const filtroLigado = computed(() => opcoesNome.value.some((n) => !marcado(n)))
const visiveis = computed(() => tipos.value.filter((t) => marcado(t.nome)))

// ── Seleção e lixeira (a peça da M-550) ───────────────────────────────
// Exclui de vez. A janela pergunta ao servidor antes (só conferir): o tipo sem uso mostra "sem uso"; o
// usado, a recusa ("2 insumos usam este tipo.") — e o Excluir o recusa de novo, com o motivo.
const rotaLote = rotaDeLote<Tipo>({ api, url: `${ROTA}/excluir-varios`, idDe: (t) => t.id })
function fraseLote(itens: Tipo[]): string {
  if (itens.length === 1) return `Excluir o tipo “${itens[0].nome}”?`
  return `Excluir os ${numeroLote(itens.length)} tipos marcados?`
}
const selecao = useSelecaoLote<Tipo>({
  itens: visiveis,
  idDe: (t) => t.id,
  nomeDe: (t) => t.nome,
  singular: 'tipo',
  plural: 'tipos',
  genero: 'o',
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
  return carregar()
}

// ── Excel ─────────────────────────────────────────────────────────────
// Todos os tipos (com ou sem filtro), em A–Z, no .csv das outras abas de Cadastros.
function baixarExcel() {
  if (!tipos.value.length) return
  const blob = new Blob(['﻿' + csvTipos(tipos.value)], { type: 'text/csv;charset=utf-8' })
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = `cadastros-marketing-tipos-${isoToday()}.csv`
  a.click()
  URL.revokeObjectURL(url)
}

// ── + Incluir e editar (a janela do nome) ─────────────────────────────
const cadAberto = ref(false)
const cadEditando = ref<Tipo | null>(null)
const cadNome = ref('')
const cadErro = ref<string | null>(null)
const cadSalvando = ref(false)

function abrirCadastro(t: Tipo | null = null) {
  if (!isAdmin.value) return
  cadAberto.value = true
  cadEditando.value = t
  cadNome.value = t?.nome ?? ''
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
    cadErro.value = 'Digite o nome do tipo.'
    return
  }
  cadSalvando.value = true
  cadErro.value = null
  try {
    if (cadEditando.value) {
      if (nome !== cadEditando.value.nome) await api(`${ROTA}/${cadEditando.value.id}`, { method: 'PATCH', body: { nome } })
    } else {
      await api(ROTA, { method: 'POST', body: { nome } })
    }
    cadSalvando.value = false
    fecharCadastro()
    await carregar()
  } catch (e: any) {
    cadErro.value = msgErro(e)
  } finally {
    cadSalvando.value = false
  }
}

await carregar()
</script>

<template>
  <div class="space-y-4 lg:-mb-[3px]">
    <!-- O topo de Cadastros: o título, as três fileiras (Cadastros › Marketing › Tipos) e a barra. -->
    <CadastrosTopo>
      <CadastrosSubAbas />
      <!-- Layout | Excel | Atualizar | + Incluir, da esquerda, como a Redes sociais. À direita, a peça da
           M-550 (Selecionar todos | lixeira | "3 tipos · 0 selecionados" ×), terminando na borda da
           tabela (48rem). -->
      <template #barra>
        <PopoverRoot>
          <PopoverTrigger as-child>
            <button
              type="button"
              class="btn btn-sm h-7 py-0"
              :class="{ 'border-primary bg-primary text-primary-foreground hover:bg-primary/90 hover:text-primary-foreground': filtroLigado }"
              :title="filtroLigado ? 'Filtrar as linhas pelo Nome (há filtro ligado)' : 'Filtrar as linhas pelo Nome'"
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
                <div class="px-1 pb-1 text-[11px] font-semibold">Nome</div>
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
          :disabled="!tipos.length"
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
              Excluir apaga o tipo de vez. Tipo usado por algum insumo não sai: troque o Tipo desses insumos antes.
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
         o Nome, à esquerda, em A–Z. Clicar na linha (Tab até ela e Enter) abre a janela de editar. -->
    <div class="rounded border-[0.75px] overflow-x-auto lg:overflow-auto lg:max-h-[max(240px,calc(100vh-340px))] max-w-3xl" data-tabela-tipos>
      <table class="tabela-padrao w-full border-collapse">
        <colgroup>
          <col class="w-8" data-coluna="selecao" />
          <col data-coluna="nome" />
        </colgroup>
        <thead class="sticky top-0 z-10">
          <tr>
            <th class="h-[34px] w-8 px-2 py-[5px]" aria-label="Seleção" data-coluna="selecao"></th>
            <th class="h-[34px] whitespace-nowrap px-2 py-[5px] text-left" data-coluna="nome">Nome</th>
          </tr>
        </thead>
        <tbody>
          <tr v-if="!visiveis.length">
            <td colspan="2" class="py-6 text-center text-muted-foreground" data-vazio>
              <Loader2 v-if="carregando" class="inline h-4 w-4 animate-spin" />
              {{ carregando ? 'Carregando...' : lido && !tipos.length ? 'Nenhum tipo' : 'Nenhuma linha' }}
            </td>
          </tr>
          <tr
            v-for="t in visiveis"
            :key="t.id"
            :class="{ 'cursor-pointer': isAdmin }"
            :tabindex="isAdmin ? 0 : undefined"
            :data-linha="t.nome"
            @click="abrirCadastro(t)"
            @keydown.enter.self="abrirCadastro(t)"
          >
            <td class="h-[34px] w-8 px-2 py-0 text-center" data-coluna="selecao" @click.stop>
              <SelecaoLoteCaixa :selecao="selecao" :item="t" />
            </td>
            <td class="h-[34px] whitespace-nowrap px-2 py-0 text-left" data-celula="nome">{{ t.nome }}</td>
          </tr>
        </tbody>
      </table>
    </div>

    <!-- + Incluir e editar: só o Nome (até 60 letras). -->
    <div
      v-if="cadAberto"
      class="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4"
      data-janela="cadastro"
      @click.self="fecharCadastro"
    >
      <div class="w-full max-w-sm rounded-lg border border-border bg-background p-4 shadow-xl space-y-3">
        <div class="flex items-center justify-between">
          <h3 class="font-semibold text-sm">{{ cadEditando ? 'Editar tipo' : 'Incluir tipo' }}</h3>
          <button class="p-1 hover:bg-muted rounded" title="Fechar" @click="fecharCadastro"><X class="h-4 w-4" /></button>
        </div>
        <div v-if="cadErro" class="rounded border border-destructive/50 bg-destructive/10 px-3 py-2 text-xs text-destructive flex items-center gap-2" data-aviso="erro">
          <AlertCircle class="h-3.5 w-3.5 shrink-0" /> {{ cadErro }}
        </div>
        <label class="block text-xs text-muted-foreground">
          Nome *
          <input
            v-model="cadNome"
            type="text"
            :maxlength="NOME_TIPO_MAX"
            placeholder="ex.: Banco de imagens"
            class="mt-1 w-full text-sm border rounded px-2 py-1 bg-background text-foreground"
            data-campo="cadastro-nome"
            @keydown.enter="salvarCadastro"
          />
        </label>
        <p v-if="cadEditando" class="text-xs text-muted-foreground" data-aviso="uso">
          {{ cadEditando.insumos === 1 ? '1 insumo usa' : `${cadEditando.insumos} insumos usam` }} este tipo: o nome novo aparece neles.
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
