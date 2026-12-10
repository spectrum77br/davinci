<script setup lang="ts">
// Cadastros › Centro de custo (M-76, Harry 25/11/2026): a aba logo depois de Produtos, com a
// mesma tela de Cadastros › Produtos sem a coluna Tipo e sem "Novo tipo" — Nome | Ações.
// Celular, Eletro e Mala NÃO são uma lista paralela: são as raízes de Cadastros › Segmentos
// (o Catálogo não é centro de custo). Esta lista é a fonte do menu "Centro de custo" das
// Categorias de venda (Cadastros › Produtos) e, depois, do cadastro do produto no Produtos 2.
// Quem vê: quem vê Cadastros › Produtos (`cadastro_produtos`). Incluir, renomear e excluir: só
// administrador (o servidor confere; aqui os botões nem aparecem para os outros).
// Regras do servidor (routers/centros_custo.py): nome até 60 letras, sem repetir; Celular,
// Eletro e Mala não mudam de nome e não saem; os outros só saem sem uso (a lixeira pergunta
// antes e mostra quantos usam). Centro novo não vira botão nas outras telas.
// M-153 (Harry 28/11/2026), etapa 1: coluna "Tabela de Preços" entre Nome e Tabela de contas, com
// uma caixinha por centro. Celular, Eletro e Mala: marcados e travados. Centro novo nasce
// desmarcado ("—" em Tabela de contas); só o administrador marca ou desmarca (os outros a veem
// travada; o servidor também recusa). Marcar grava na hora (PATCH /api/centros-custo/{id}/
// tabela-precos): o servidor cria, numa operação só, a raiz em Segmentos com o nome do centro — a
// linha passa a mostrar "Contas X", o centro vira botão na Tabela de Preços e aceita categoria de
// venda. Desmarcar só sem categoria de venda, conta ou linha; recusado, a mensagem do servidor
// aparece e a caixinha volta marcada. As linhas ficam em A–Z (só na tela). Barra: Atualizar (mesmo
// efeito do botão de antes) | + Novo cadastro, no tamanho da barra de Cadastros › Produtos.
// M-413 (Harry 03/12/2026): o topo é o de Cadastros (components/CadastrosTopo.vue): título
// "Cadastros", as duas fileiras e a barra Atualizar | + Novo cadastro, da esquerda. Saiu o título
// "Centro de custo". A tabela é a de antes; só a moldura muda.
// M-552 (Harry 06/12/2026, pedido do dono; regra 18 do PADRAO-ESTETICO): incluir e excluir como
// Estoque › Produtos, com a peça comum da M-550 (composables/useSelecaoLote.ts,
// components/SelecaoLote*.vue). Saiu a coluna Ações (lápis e lixeira de um por vez): a caixinha de
// seleção vem na 1ª coluna, depois Nome | Vendas | Tabela de contas. Na barra, Atualizar | + Incluir
// (branco; abre a janela do "+ Novo cadastro", que sai) e, à direita, Selecionar todos | lixeira |
// "4 centros de custo · 0 selecionados" (o × limpa). Clicar no Nome ou na Tabela de contas abre a
// janela do lápis; a caixinha Vendas grava como antes, sem marcar a linha nem abrir janela. Só o
// administrador inclui, edita e exclui (o servidor confere): para os outros, + Incluir, lixeira e
// caixinhas desligados com a dica "Só administrador", e a linha não abre. A lixeira abre "Excluir
// selecionados" com o detalhe de cada um, do servidor (POST /api/centros-custo/excluir-varios no
// modo "só conferir": "fixo, não pode sair", "em uso em …" ou "sem uso"; o Excluir só liga quando
// ele chega) e o texto da confirmação de antes ("Excluir “Nome”?", "Ninguém usa este centro de
// custo."). Só o Excluir chama a exclusão (a mesma rota, cada id pelas travas do DELETE de um só);
// os recusados seguem marcados, com o motivo no aviso do fim ("Celular: fixo, não pode sair"). O
// Atualizar limpa a seleção; a releitura depois do Excluir, não.
// M-674 (Harry 09/12/2026, pedido do dono): coluna "Compras" entre Vendas e Tabela de contas, cópia
// da Vendas — a caixinha escolhe quais centros têm aba na Compras (/importacao; a Compras passa a
// ler a chave num 2º pedido). Celular, Eletro e Mala marcados e cinza; só o administrador marca
// (PATCH /api/centros-custo/{id}/compras, grava na hora; recusado, a caixinha volta).
import { AlertCircle, Loader2, Plus, RefreshCw, X } from 'lucide-vue-next'
import { detalheTextoLote, numeroLote, rotaDeLote, useSelecaoLote, type DetalhesLote } from '~/composables/useSelecaoLote'

definePageMeta({
  // M-148: sub-aba do grupo Cadastros, em /cadastros/centro-custo; o endereço antigo
  // leva para cá (nuxt.config.ts, routeRules).
  path: '/cadastros/centro-custo',
  middleware: ['permission'],
  permission: { resource: 'cadastro_produtos', action: 'view' },
})

// M-136: tabela_contas vem pronta do servidor ("Contas Celular"…), só para ver; sem raiz, vazio.
// M-153: tabela_precos = a caixinha "Tabela de Preços" (sempre verdadeira em Celular, Eletro e Mala).
type Centro = {
  id: string
  nome: string
  fixo: boolean
  segment_id: string | null
  tabela_contas?: string | null
  tabela_precos?: boolean
  // M-674: a caixinha "Compras" (sempre verdadeira em Celular, Eletro e Mala).
  compras?: boolean
}
// A mesma frase do servidor (services/centros_custo.MSG_FIXO_NOME).
const MSG_FIXO = 'Celular, Eletro e Mala não mudam de nome: o sistema procura esses nomes em outras telas.'

const { api } = useApi()
const auth = useAuthStore()
const isAdmin = computed(() => auth.user?.role === 'admin')

const centros = ref<Centro[]>([])
const loading = ref(false)
const error = ref<string | null>(null)

// A mensagem que o servidor manda (detail.mensagem) é frase de gente; o resto vira o código.
function msgErro(e: any): string {
  const d = e?.data?.detail
  if (d && typeof d === 'object' && d.mensagem) return d.mensagem
  if (typeof d === 'string') return d
  return d?.code || e?.message || 'erro'
}

async function load() {
  loading.value = true
  error.value = null
  try {
    centros.value = await api<Centro[]>('/api/centros-custo')
  } catch (e: any) {
    error.value = msgErro(e)
  } finally {
    loading.value = false
  }
}

// M-153: as linhas em A–Z pelo nome (só a ordem da tela; a API manda como sempre).
const centrosAZ = computed(() => [...centros.value].sort((a, b) => a.nome.localeCompare(b.nome, 'pt-BR')))

// ---------------------------------------------------------------- M-552: incluir/excluir vários
// A peça de seleção: as linhas são as da tela (A–Z; sem busca nem filtro); não guarda seleção.
const LIVRE = 'sem uso'
const rotaLote = rotaDeLote<Centro>({ api, url: '/api/centros-custo/excluir-varios', idDe: (c) => c.id })
// A pergunta de antes ("Excluir “Brinquedos”?") com um só; com vários, a da peça.
function fraseLote(itens: Centro[]): string {
  if (itens.length === 1) return `Excluir “${itens[0].nome}”?`
  return `Excluir os ${numeroLote(itens.length)} centros de custo marcados?`
}
// O texto de antes de quem ninguém usa ("Ninguém usa este centro de custo."), quando todos os
// marcados chegaram "sem uso"; o fixo e o em uso ficam com o detalhe ao lado do nome.
function ninguemUsa(itens: Centro[], detalhes: DetalhesLote | null): string {
  if (!detalhes || !itens.length) return ''
  if (!itens.every((c) => detalheTextoLote(detalhes[c.id]) === LIVRE)) return ''
  return itens.length === 1 ? 'Ninguém usa este centro de custo.' : 'Ninguém usa estes centros de custo.'
}
const selecao = useSelecaoLote<Centro>({
  itens: centrosAZ,
  idDe: (c) => c.id,
  nomeDe: (c) => c.nome,
  singular: 'centro de custo',
  plural: 'centros de custo',
  genero: 'o',
  excluir: {
    pode: isAdmin,
    dica: 'Só administrador',
    detalhe: rotaLote.detalhe,
    lote: rotaLote.lote,
    frase: (itens) => fraseLote(itens),
  },
  aoTerminar: () => load(),
})
// O Atualizar limpa a seleção antes de reler (o mesmo efeito de antes, mais a seleção).
async function atualizar() {
  selecao.limpar()
  await load()
}
// Clicar no Nome ou na Tabela de contas (a linha, menos a caixinha de seleção e a Vendas) abre a
// janela do lápis; só o administrador, como o lápis de antes.
function abrirLinha(c: Centro) {
  if (isAdmin.value) abrirCadastro(c)
}

await load()

// ---------------------------------------------------------------- M-153: caixinha "Tabela de Preços"
const MSG_FIXO_TABELA = 'Celular, Eletro e Mala ficam sempre na tela Vendas.'
// O centro cuja caixinha está gravando (as outras esperam).
const tabelaSalvando = ref<string | null>(null)

function tabelaTravada(c: Centro): boolean {
  return c.fixo || !isAdmin.value || tabelaSalvando.value !== null
}

function tabelaTitulo(c: Centro): string {
  if (c.fixo) return MSG_FIXO_TABELA
  if (!isAdmin.value) return 'Só o administrador marca ou desmarca.'
  return c.tabela_precos ? 'Tirar da tela Vendas' : 'Colocar na tela Vendas'
}

// Grava ao clicar. Recusado (centro com categoria de venda, conta ou linha; nome de outra raiz),
// a mensagem do servidor aparece e a caixinha volta ao que estava.
async function alternarTabela(c: Centro, ev: Event) {
  const input = ev.target as HTMLInputElement
  const marcar = input.checked
  if (c.fixo || !isAdmin.value || tabelaSalvando.value) {
    input.checked = !!c.tabela_precos
    return
  }
  tabelaSalvando.value = c.id
  error.value = null
  try {
    const out = await api<Centro>(`/api/centros-custo/${c.id}/tabela-precos`, {
      method: 'PATCH',
      body: { tabela_precos: marcar },
    })
    Object.assign(c, out)
  } catch (e: any) {
    error.value = msgErro(e)
  } finally {
    input.checked = !!c.tabela_precos
    tabelaSalvando.value = null
  }
}

// ---------------------------------------------------------------- M-674: caixinha "Compras"
const MSG_FIXO_COMPRAS = 'Celular, Eletro e Mala ficam sempre na tela Compras.'
// O centro cuja caixinha Compras está gravando (as outras esperam), como na Vendas.
const comprasSalvando = ref<string | null>(null)

function comprasTravada(c: Centro): boolean {
  return c.fixo || !isAdmin.value || comprasSalvando.value !== null
}

function comprasTitulo(c: Centro): string {
  if (c.fixo) return MSG_FIXO_COMPRAS
  if (!isAdmin.value) return 'Só o administrador marca ou desmarca.'
  return c.compras ? 'Tirar da tela Compras' : 'Colocar na tela Compras'
}

// Grava ao clicar; na falha, a faixa vermelha de sempre e a caixinha volta ao que estava salvo.
async function alternarCompras(c: Centro, ev: Event) {
  const input = ev.target as HTMLInputElement
  const marcar = input.checked
  if (c.fixo || !isAdmin.value || comprasSalvando.value) {
    input.checked = !!c.compras
    return
  }
  comprasSalvando.value = c.id
  error.value = null
  try {
    const out = await api<Centro>(`/api/centros-custo/${c.id}/compras`, {
      method: 'PATCH',
      body: { compras: marcar },
    })
    Object.assign(c, out)
  } catch (e: any) {
    error.value = msgErro(e)
  } finally {
    input.checked = !!c.compras
    comprasSalvando.value = null
  }
}

// ---------------------------------------------------------------- + Novo cadastro / lápis
const cadAberto = ref(false)
const cadEditando = ref<Centro | null>(null)
const cadNome = ref('')
const cadErro = ref<string | null>(null)
const cadSalvando = ref(false)

function abrirCadastro(c: Centro | null = null) {
  cadAberto.value = true
  cadEditando.value = c
  cadNome.value = c?.nome ?? ''
  cadErro.value = null
}

function fecharCadastro() {
  cadAberto.value = false
  cadEditando.value = null
}

async function salvarCadastro() {
  if (!cadNome.value.trim()) {
    cadErro.value = 'Digite o nome.'
    return
  }
  cadSalvando.value = true
  cadErro.value = null
  try {
    if (cadEditando.value) {
      await api(`/api/centros-custo/${cadEditando.value.id}`, { method: 'PATCH', body: { nome: cadNome.value } })
    } else {
      await api('/api/centros-custo', { method: 'POST', body: { nome: cadNome.value } })
    }
    fecharCadastro()
    await load()
  } catch (e: any) {
    cadErro.value = msgErro(e)
  } finally {
    cadSalvando.value = false
  }
}
</script>

<template>
  <div class="space-y-4 lg:-mb-[3px]">
    <!-- M-413 (03/12/2026): o topo de Cadastros (components/CadastrosTopo.vue): o título
         "Cadastros", as duas fileiras e a barra. Saiu o título "Centro de custo" (a fileira já diz
         qual é). -->
    <CadastrosTopo>
      <CadastrosSubAbas />
      <!-- M-153: Atualizar (o botão de recarga de antes, mesmo efeito) | + Novo cadastro, no tamanho da barra
           de Cadastros › Produtos (btn btn-sm h-7 py-0: 12px, peso 500, 28px, raio 8px). M-413: da
           esquerda, os dois cheios na cor do tema.
           M-552: Atualizar (limpa a seleção e relê) | + Incluir (branco; a janela do "+ Novo
           cadastro", que sai; para quem não é administrador, desligado com a dica) e, à direita, a
           barra da peça da M-550: Selecionar todos | lixeira | "4 centros de custo · 0
           selecionados" ×. O grupo termina na borda direita da tabela (max-w-3xl = 48rem). -->
      <template #barra>
        <button class="btn btn-sm btn-primary h-7 py-0" :disabled="loading" data-acao="atualizar" @click="atualizar">
          <RefreshCw class="size-4 mr-1" :class="{ 'animate-spin': loading }" /> Atualizar
        </button>
        <button
          type="button"
          class="btn btn-sm h-7 py-0"
          :disabled="!isAdmin"
          :title="isAdmin ? undefined : 'Só administrador'"
          data-acao="incluir"
          @click="abrirCadastro()"
        >
          <Plus class="size-4 mr-1" /> Incluir
        </button>
        <SelecaoLoteBarra :selecao="selecao" class="mr-[max(0px,calc(100%_-_48rem))]">
          <template #janela="{ itens, detalhes }">
            <!-- O texto da confirmação de antes, quando ninguém usa os marcados. -->
            <p v-if="ninguemUsa(itens, detalhes)" class="text-xs text-muted-foreground" data-aviso="livre">{{ ninguemUsa(itens, detalhes) }}</p>
          </template>
        </SelecaoLoteBarra>
      </template>
    </CadastrosTopo>

    <div v-if="error" class="rounded border border-destructive/50 bg-destructive/10 px-3 py-2 text-sm text-destructive flex items-center gap-2">
      <AlertCircle class="h-4 w-4" /> {{ error }}
    </div>

    <!-- M-552: o fim do Excluir — "2 excluídos" e, em vermelho, os recusados com o motivo. -->
    <SelecaoLoteResultado :selecao="selecao" class="max-w-3xl" />

    <!-- Linhas da mesma altura (h-8).
         M-241 (02/12/2026): tabela no padrão do tema (.tabela-padrao, globals.css): cabeçalho e
         linha com o mouse na cor do tema, células brancas 12px/400 pretas, tudo no centro e só o
         Nome à esquerda, sem linha vertical; uma moldura só, a de fora (0,75px, raio 4px); a
         caixinha na cor do tema (accent-primary). Saíram a borda, o fundo cinza, o hover, o
         negrito e o alinhamento próprios das células, que venciam os comuns.
         M-136: "Tabela de contas" (só texto, sem clique) antes de Ações. Vazio (centro sem raiz)
         aparece como "—". M-153: "Tabela de Preços" entre Nome e Tabela de contas, com 144px e a
         caixinha de 16px no meio; Nome e Tabela de contas dividem o resto em partes iguais
         (table-fixed: as colunas sem largura no colgroup ficam com a mesma).
         M-413 (03/12/2026): só a moldura muda — 13px abaixo da barra; a partir de 1024px rola por
         dentro com o cabeçalho parado, até calc(100vh − 340px; 290 até a M-692, que trouxe a 3ª fileira) e nunca menos de 240px; abaixo
         disso a página rola.
         M-552: sem a coluna Ações; a caixinha de seleção na 1ª coluna (32px, cabeçalho vazio),
         depois Nome (à esquerda), Vendas e Tabela de contas.
         M-674: "Compras" entre Vendas e Tabela de contas, a mesma largura (144px) e caixinha. -->
    <div class="rounded border-[0.75px] overflow-x-auto lg:overflow-auto lg:max-h-[max(240px,calc(100vh-340px))] max-w-3xl">
      <table class="tabela-padrao w-full table-fixed text-sm border-collapse">
        <colgroup>
          <col class="w-8" data-coluna="selecao" />
          <col />
          <col class="w-[144px]" data-coluna="tabela-precos" />
          <col class="w-[144px]" data-coluna="compras" />
          <col />
        </colgroup>
        <thead class="sticky top-0 z-10">
          <tr>
            <th class="px-2 py-2" aria-label="Seleção"></th>
            <th class="px-2 py-2 text-left">Nome</th>
            <th class="px-2 py-2">Vendas</th>
            <th class="px-2 py-2">Compras</th>
            <th class="px-2 py-2">Tabela de contas</th>
          </tr>
        </thead>
        <tbody>
          <tr v-if="loading && !centros.length">
            <td colspan="5" class="text-center py-6 text-xs text-muted-foreground">
              <Loader2 class="inline h-4 w-4 animate-spin" /> carregando…
            </td>
          </tr>
          <tr v-else-if="!centros.length">
            <td colspan="5" class="text-center py-6 text-xs text-muted-foreground">Nenhum centro de custo.</td>
          </tr>
          <!-- M-552: clicar no Nome ou na Tabela de contas abre a janela do lápis (só o
               administrador; pelo teclado, Tab até a linha e Enter). A caixinha de seleção só
               marca; a caixinha Vendas só grava (nenhuma das duas abre a janela). -->
          <tr
            v-for="c in centrosAZ"
            :key="c.id"
            class="h-8"
            :class="{ 'cursor-pointer': isAdmin }"
            :tabindex="isAdmin ? 0 : undefined"
            :data-centro="c.nome"
            @click="abrirLinha(c)"
            @keydown.enter.self="abrirLinha(c)"
          >
            <td class="px-2 py-1 text-center" data-coluna="selecao" @click.stop>
              <SelecaoLoteCaixa :selecao="selecao" :item="c" />
            </td>
            <td class="px-2 py-1 truncate text-left" data-coluna="nome">{{ c.nome }}</td>
            <td class="px-2 py-1" data-coluna="tabela-precos" :title="tabelaTitulo(c)" @click.stop>
              <input
                type="checkbox"
                class="size-4 align-middle accent-primary"
                :checked="!!c.tabela_precos"
                :disabled="tabelaTravada(c)"
                :aria-label="`Vendas: ${c.nome}`"
                data-acao="tabela-precos"
                @change="alternarTabela(c, $event)"
              />
            </td>
            <td class="px-2 py-1" data-coluna="compras" :title="comprasTitulo(c)" @click.stop>
              <input
                type="checkbox"
                class="size-4 align-middle accent-primary"
                :checked="!!c.compras"
                :disabled="comprasTravada(c)"
                :aria-label="`Compras: ${c.nome}`"
                data-acao="compras"
                @change="alternarCompras(c, $event)"
              />
            </td>
            <td class="px-2 py-1 truncate" data-coluna="tabela-contas">{{ c.tabela_contas || '—' }}</td>
          </tr>
        </tbody>
      </table>
    </div>

    <!-- + Novo cadastro e lápis: só o nome. Celular, Eletro e Mala: o lápis explica por que
         não mudam de nome (o campo fica travado). -->
    <div
      v-if="cadAberto"
      class="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4"
      data-janela="cadastro"
      @click.self="fecharCadastro"
    >
      <div class="w-full max-w-sm rounded-lg border border-border bg-background p-4 shadow-xl space-y-3">
        <div class="flex items-center justify-between">
          <h3 class="font-semibold text-sm">{{ cadEditando ? 'Editar centro de custo' : 'Novo centro de custo' }}</h3>
          <button class="p-1 hover:bg-muted rounded" title="Fechar" @click="fecharCadastro"><X class="h-4 w-4" /></button>
        </div>
        <div v-if="cadErro" class="rounded border border-destructive/50 bg-destructive/10 px-3 py-2 text-xs text-destructive flex items-center gap-2">
          <AlertCircle class="h-3.5 w-3.5 shrink-0" /> {{ cadErro }}
        </div>
        <p
          v-if="cadEditando?.fixo"
          class="rounded border border-amber-300 bg-amber-50 dark:bg-amber-900/15 px-3 py-2 text-xs text-amber-800 dark:text-amber-300"
          data-aviso="fixo"
        >
          {{ MSG_FIXO }}
        </p>
        <label class="block text-xs text-muted-foreground">
          Nome
          <input
            v-model="cadNome"
            type="text"
            maxlength="60"
            placeholder="ex.: Brinquedos"
            :disabled="cadEditando?.fixo"
            class="mt-1 w-full text-sm border rounded px-2 py-1 bg-background text-foreground disabled:opacity-60"
            data-campo="cadastro-nome"
            @keydown.enter="salvarCadastro"
          />
        </label>
        <div class="flex justify-end gap-2">
          <Button size="sm" variant="ghost" @click="fecharCadastro">{{ cadEditando?.fixo ? 'Fechar' : 'Cancelar' }}</Button>
          <Button v-if="!cadEditando?.fixo" size="sm" :disabled="cadSalvando" data-acao="salvar-cadastro" @click="salvarCadastro">
            <Loader2 v-if="cadSalvando" class="size-4 mr-1 animate-spin" /> Salvar
          </Button>
        </div>
      </div>
    </div>
  </div>
</template>
