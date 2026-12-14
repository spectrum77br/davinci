<script setup lang="ts">
// M-550 (Harry 06/12/2026, regra 18 do PADRAO-ESTETICO): a barra da direita do padrão incluir/
// excluir de Estoque › Produtos e a janela "Excluir selecionados". A lógica é do
// composables/useSelecaoLote.ts (a tela cria a peça e passa aqui); a caixinha da linha/cartão é o
// SelecaoLoteCaixa.vue; o aviso do fim, o SelecaoLoteResultado.vue. O "+ Incluir" é da tela. Como
// usar: components/SelecaoLote.LEIAME.md.
//
// Nesta ordem: "Selecionar todos" (as linhas visíveis), os botões extras da tela, a lixeira e o
// contador "N cores · N selecionadas" com o × (só com marcadas; limpa a seleção). Lixeira e extras
// desligados sem marcadas; sem a permissão, desligados com a dica de hoje (ex. "Só administrador");
// sem nenhuma permissão, as caixinhas também. O desenho é o da tela Pedidos transições (M-543):
// lixeira quadrada de 28px (40px no celular), contador 12px cinza, × de 20px, caixinha de 16px na
// cor do tema. Fica no lugar da barra onde a tela a põe (no CadastrosTopo, no slot `barra`); a
// classe da tela (ex. a margem da direita da moldura) vai na raiz.
//
// A janela (no <body>, por cima de tudo): o título, a frase, os nomes marcados (com o detalhe do
// servidor, quando a ação tem; "Conferindo…" até ele chegar) e o slot `janela` da tela (avisos de
// hoje, menu de destino, campo de confirmação dupla), com { acao, itens, detalhes }. O botão só liga
// com o detalhe que chegou, a condição da tela cumprida e até 1.000 marcados; enquanto roda, ninguém
// fecha a janela e o botão diz "Excluindo…" (ou "Excluindo 2 de 5…", com andamento). O foco vai
// para a janela ao abrir (Esc fecha; o Tab gira só dentro dela) e volta ao botão que a abriu.
import { nextTick, ref, watch, type PropType } from 'vue'
import { Loader2, Trash2 } from 'lucide-vue-next'
import type { AcaoLote, SelecaoLote } from '~/composables/useSelecaoLote'
import { MOTIVO_LIMITE_LOTE } from '~/composables/useSelecaoLote'

const props = defineProps({ selecao: { type: Object as PropType<SelecaoLote>, required: true } })

// ---------------------------------------------------------------- o foco da janela
const dialogo = ref<HTMLElement | null>(null)
let voltarPara: HTMLElement | null = null
watch(
  () => !!props.selecao.janelaAcao,
  (aberta, antes) => {
    if (typeof document === 'undefined' || aberta === antes) return
    if (aberta) {
      voltarPara = document.activeElement instanceof HTMLElement ? document.activeElement : null
      nextTick(() => dialogo.value?.focus())
    } else {
      const alvo = voltarPara
      voltarPara = null
      if (alvo?.isConnected) nextTick(() => alvo.focus())
    }
  },
)
const FOCAVEIS = 'button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), a[href], [tabindex]:not([tabindex="-1"])'
// O Tab não sai da janela (a página de trás está coberta).
function girarFoco(e: KeyboardEvent) {
  const caixa = dialogo.value
  if (!caixa) return
  const lista = [...caixa.querySelectorAll<HTMLElement>(FOCAVEIS)]
  if (!lista.length) return e.preventDefault()
  const primeiro = lista[0]
  const ultimo = lista[lista.length - 1]
  const atual = document.activeElement
  if (e.shiftKey && (atual === primeiro || atual === caixa)) {
    e.preventDefault()
    ultimo.focus()
  } else if (!e.shiftKey && (atual === ultimo || !caixa.contains(atual))) {
    e.preventDefault()
    primeiro.focus()
  }
}

// "Excluir selecionadas" (o gênero da tela).
const marcadosTexto = (a: AcaoLote<any>) => `${a.rotulo} selecionad${props.selecao.genero}s`
// A dica do botão: sem permissão, a de hoje; com, o que ele faz.
const dicaDe = (a: AcaoLote<any>) => (props.selecao.podeUsar(a) ? marcadosTexto(a) : a.dica || 'Sem permissão')
const desligado = (a: AcaoLote<any>) => !props.selecao.selecionados.length || !props.selecao.podeUsar(a)
</script>

<template>
  <div class="ml-auto flex items-center gap-2" data-selecao>
    <label
      class="flex items-center gap-1.5 whitespace-nowrap text-xs font-medium"
      :class="selecao.podeMarcar ? 'cursor-pointer' : 'cursor-not-allowed opacity-60'"
      :title="selecao.podeMarcar ? undefined : selecao.dicaMarcar"
    >
      <input
        type="checkbox"
        class="size-4 shrink-0 accent-primary"
        :checked="selecao.todosMarcados"
        :disabled="!selecao.podeMarcar || !selecao.itens.length"
        data-acao="selecionar-todos"
        @change="selecao.alternarTodos()"
      />
      Selecionar todos
    </label>
    <button
      v-for="a in selecao.extras"
      :key="a.chave"
      type="button"
      class="btn btn-sm h-7 py-0"
      :disabled="desligado(a)"
      :title="dicaDe(a)"
      :data-acao="`extra-${a.chave}`"
      @click="selecao.abrir(a)"
    >
      <component :is="a.icone" v-if="a.icone" class="size-4 mr-1" />
      {{ a.rotulo }}
    </button>
    <button
      v-if="selecao.excluir"
      type="button"
      class="btn btn-sm h-7 w-7 p-0 max-lg:w-10"
      :disabled="desligado(selecao.excluir)"
      :title="dicaDe(selecao.excluir)"
      :aria-label="marcadosTexto(selecao.excluir)"
      data-acao="excluir-selecionados"
      @click="selecao.abrir(selecao.excluir)"
    >
      <Trash2 class="size-4" />
    </button>
    <span class="flex items-center gap-1 whitespace-nowrap text-xs text-muted-foreground" data-contador>
      {{ selecao.contador }}
      <button
        v-if="selecao.selecionados.length"
        type="button"
        class="inline-flex size-5 items-center justify-center rounded text-sm leading-none hover:bg-muted"
        title="Limpar seleção"
        aria-label="Limpar seleção"
        data-acao="limpar-selecao"
        @click="selecao.limpar()"
      >×</button>
    </span>

    <!-- A janela: pergunta sempre, com a lista do que vai. Enquanto roda, não fecha. -->
    <Teleport to="body">
      <div
        v-if="selecao.janelaAcao"
        class="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4"
        data-janela="selecao-lote"
        @click.self="selecao.fechar()"
      >
        <div
          ref="dialogo"
          class="w-full max-w-sm rounded-lg border border-border bg-background p-4 shadow-xl space-y-3 outline-none"
          role="dialog"
          aria-modal="true"
          :aria-label="selecao.titulo"
          tabindex="-1"
          @keydown.esc="selecao.fechar()"
          @keydown.tab="girarFoco"
        >
          <h3 class="text-base font-semibold" data-texto="titulo">{{ selecao.titulo }}</h3>
          <!-- M-828 (13/12/2026): a frase vazia (a tela que diz tudo no slot `janela`) não deixa um parágrafo em branco. -->
          <p v-if="selecao.frase" class="text-xs" data-texto="frase">{{ selecao.frase }}</p>
          <ul v-if="selecao.mostrarLista" class="max-h-48 overflow-y-auto list-disc pl-4 text-xs space-y-0.5" data-lista-selecao>
            <li v-for="t in selecao.janelaItens" :key="selecao.idDe(t)">
              {{ selecao.nomeDe(t) }}<span v-if="selecao.detalheTexto(t)" class="text-muted-foreground" data-detalhe> — {{ selecao.detalheTexto(t) }}</span>
            </li>
          </ul>
          <p
            v-if="selecao.acimaDoLimite"
            class="rounded border border-destructive/50 bg-destructive/10 px-3 py-2 text-xs text-destructive"
            data-aviso="limite"
          >{{ MOTIVO_LIMITE_LOTE }}</p>
          <p
            v-else-if="!selecao.detalheChegou && !selecao.detalheErro"
            class="flex items-center gap-1 text-xs text-muted-foreground"
            data-aviso="detalhe-carregando"
          >
            <Loader2 class="size-3 animate-spin" /> Conferindo…
          </p>
          <p
            v-if="selecao.detalheErro"
            class="flex items-center gap-2 rounded border border-destructive/50 bg-destructive/10 px-3 py-2 text-xs text-destructive"
            data-aviso="detalhe-erro"
          >
            <span class="min-w-0 flex-1">{{ selecao.detalheErro }}</span>
            <button type="button" class="shrink-0 underline" data-acao="detalhe-de-novo" @click="selecao.carregarDetalhe()">Tentar de novo</button>
          </p>
          <slot name="janela" :acao="selecao.janelaAcao" :itens="selecao.janelaItens" :detalhes="selecao.detalhes" />
          <div class="flex justify-end gap-2">
            <button
              type="button"
              class="btn btn-sm btn-ghost h-7 py-0"
              :disabled="selecao.rodando"
              data-acao="cancelar-selecao"
              @click="selecao.fechar()"
            >Cancelar</button>
            <button
              type="button"
              class="btn btn-sm h-7 py-0"
              :class="selecao.janelaAcao.chave === 'excluir' ? 'btn-destructive' : 'btn-primary'"
              :disabled="!selecao.podeConfirmar"
              data-acao="confirmar-selecao"
              @click="selecao.confirmar()"
            >
              <template v-if="selecao.rodando">
                <Loader2 class="size-4 mr-1 animate-spin" /> {{ selecao.textoRodando }}
              </template>
              <template v-else>{{ selecao.textoBotao }}</template>
            </button>
          </div>
        </div>
      </div>
    </Teleport>
  </div>
</template>
