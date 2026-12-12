<script setup lang="ts">
// M-756 (Prévia 144, 11/12/2026): Cadastros › Contas › Plataforma — o cadastro único das plataformas
// do sistema (GET /api/plataformas; composables/usePlataformas.ts). Nasce com as 11 de antes, na
// ordem de antes. Padrão dos outros cadastros (Centro de custo): Atualizar | + Incluir e, à direita,
// Selecionar todos | lixeira | "N plataformas · 0 selecionadas". Coluna Nome, na ordem do cadastro
// (não em A–Z: a ordem é a das colunas e abas das outras telas), e Ordem (↑ ↓).
// - Incluir: só o nome; o código sai do nome (minúsculo, sem acento nem espaço) e nunca muda. Entra
//   no fim da ordem.
// - Renomear (clique na linha), mudar a ordem (↑ ↓) e excluir: só administrador. Para quem não é,
//   + Incluir e a lixeira ficam desligados ("Só administrador"), a linha não abre e as setas somem.
// - Excluir fica bloqueado enquanto alguma conta, empresa, número de celular ou pedido usar a
//   plataforma; a janela e a recusa dizem quais (o servidor conta).
// - Depois de mudar, a lista nova vale na hora nas telas abertas que leem o cadastro
//   (aplicarPlataformas).
// - M-783 (Prévia 144, foto 7): coluna Símbolo antes do Nome — a imagem em 22 px (a enviada ou, sem
//   ela, o desenho de hoje; Shein e plataforma nova: a bolinha com a inicial e "(sem símbolo)").
//   Administrador: "Trocar" (PNG, JPG ou SVG até 200 KB, de preferência quadrada) e, com imagem
//   própria, "Tirar" (volta ao desenho). Vale na hora em Cadastros › Contas (título dos grupos).
import { AlertCircle, ArrowDown, ArrowUp, Loader2, Plus, RefreshCw, X } from 'lucide-vue-next'
import { detalheTextoLote, numeroLote, rotaDeLote, useSelecaoLote, type DetalhesLote } from '~/composables/useSelecaoLote'
import { aplicarPlataformas, type Plataforma } from '~/composables/usePlataformas'

definePageMeta({
  path: '/cadastros/plataforma',
  middleware: ['permission'],
  permission: { resource: 'lojas_info', action: 'view' },
})

const { api } = useApi()
const auth = useAuthStore()
const isAdmin = computed(() => auth.user?.role === 'admin')

const plataformas = ref<Plataforma[]>([])
const loading = ref(false)
const error = ref<string | null>(null)

function msgErro(e: any): string {
  const d = e?.data?.detail
  if (d && typeof d === 'object' && d.mensagem) return d.mensagem
  if (typeof d === 'string') return d
  return d?.code || e?.message || 'erro'
}

function guardar(lista: Plataforma[]) {
  plataformas.value = lista
  // Só no navegador: no servidor (SSR) o estado do módulo é de todos os usuários.
  if (typeof window !== 'undefined') aplicarPlataformas(lista)
}

async function load() {
  loading.value = true
  error.value = null
  try {
    guardar(await api<Plataforma[]>('/api/plataformas'))
  } catch (e: any) {
    error.value = msgErro(e)
  } finally {
    loading.value = false
  }
}

// Na ordem do cadastro (o servidor já manda assim).
const naOrdem = computed(() => [...plataformas.value].sort((a, b) => a.ordem - b.ordem || a.codigo.localeCompare(b.codigo)))

const LIVRE = 'sem uso'
const rotaLote = rotaDeLote<Plataforma>({ api, url: '/api/plataformas/excluir-varios', idDe: (p) => p.codigo })
function fraseLote(itens: Plataforma[]): string {
  if (itens.length === 1) return `Excluir “${itens[0].nome}”?`
  return `Excluir as ${numeroLote(itens.length)} plataformas marcadas?`
}
function ninguemUsa(itens: Plataforma[], detalhes: DetalhesLote | null): string {
  if (!detalhes || !itens.length) return ''
  if (!itens.every((p) => detalheTextoLote(detalhes[p.codigo]) === LIVRE)) return ''
  return itens.length === 1 ? 'Ninguém usa esta plataforma.' : 'Ninguém usa estas plataformas.'
}
const selecao = useSelecaoLote<Plataforma>({
  itens: naOrdem,
  idDe: (p) => p.codigo,
  nomeDe: (p) => p.nome,
  singular: 'plataforma',
  plural: 'plataformas',
  genero: 'a',
  excluir: {
    pode: isAdmin,
    dica: 'Só administrador',
    detalhe: rotaLote.detalhe,
    lote: rotaLote.lote,
    frase: (itens) => fraseLote(itens),
  },
  aoTerminar: () => load(),
})
async function atualizar() {
  selecao.limpar()
  await load()
}
function abrirLinha(p: Plataforma) {
  if (isAdmin.value) abrirCadastro(p)
}

await load()

// ---------------------------------------------------------------- Ordem (↑ ↓)
const movendo = ref<string | null>(null)
async function mover(p: Plataforma, direcao: 'subir' | 'descer') {
  if (!isAdmin.value || movendo.value) return
  movendo.value = p.codigo
  error.value = null
  try {
    guardar(await api<Plataforma[]>(`/api/plataformas/${p.codigo}/mover`, { method: 'POST', body: { direcao } }))
  } catch (e: any) {
    error.value = msgErro(e)
  } finally {
    movendo.value = null
  }
}

// ---------------------------------------------------------------- Símbolo (M-783)
// As que já têm desenho próprio no AtendimentoIconePlataforma; as outras saem com a bolinha da inicial.
const COM_DESENHO = new Set(['ml', 'shopee', 'amazon', 'aliexpress', 'temu', 'tiktok', 'magalu', 'carrefour', 'netshoes', 'site'])
const SIMBOLO_MAX_BYTES = 200 * 1024
const SIMBOLO_TIPOS = ['image/png', 'image/jpeg', 'image/svg+xml']
const arquivoSimbolo = ref<HTMLInputElement | null>(null)
const simboloDe = ref<Plataforma | null>(null)
const simboloSalvando = ref<string | null>(null)

function semSimbolo(p: Plataforma): boolean {
  return !p.simbolo && !COM_DESENHO.has(p.codigo)
}
function escolherSimbolo(p: Plataforma) {
  if (!isAdmin.value || simboloSalvando.value) return
  simboloDe.value = p
  error.value = null
  if (arquivoSimbolo.value) {
    arquivoSimbolo.value.value = ''
    arquivoSimbolo.value.click()
  }
}
async function aoEscolherSimbolo(ev: Event) {
  const p = simboloDe.value
  const file = (ev.target as HTMLInputElement | null)?.files?.[0]
  if (!p || !file) return
  const tipoOk = SIMBOLO_TIPOS.includes(file.type) || /\.(png|jpe?g|svg)$/i.test(file.name)
  if (!tipoOk) {
    error.value = 'Envie uma imagem PNG, JPG ou SVG.'
    return
  }
  if (file.size > SIMBOLO_MAX_BYTES) {
    error.value = 'A imagem passa de 200 KB. Envie uma menor.'
    return
  }
  simboloSalvando.value = p.codigo
  try {
    const fd = new FormData()
    fd.append('file', file)
    await api(`/api/plataformas/${p.codigo}/simbolo`, { method: 'PUT', body: fd })
    await load()
  } catch (e: any) {
    error.value = msgErro(e)
  } finally {
    simboloSalvando.value = null
    simboloDe.value = null
  }
}
async function tirarSimbolo(p: Plataforma) {
  if (!isAdmin.value || simboloSalvando.value || !p.simbolo) return
  simboloSalvando.value = p.codigo
  error.value = null
  try {
    await api(`/api/plataformas/${p.codigo}/simbolo`, { method: 'DELETE' })
    await load()
  } catch (e: any) {
    error.value = msgErro(e)
  } finally {
    simboloSalvando.value = null
  }
}

// ---------------------------------------------------------------- + Incluir / renomear
const cadAberto = ref(false)
const cadEditando = ref<Plataforma | null>(null)
const cadNome = ref('')
const cadErro = ref<string | null>(null)
const cadSalvando = ref(false)

function abrirCadastro(p: Plataforma | null = null) {
  cadAberto.value = true
  cadEditando.value = p
  cadNome.value = p?.nome ?? ''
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
      await api(`/api/plataformas/${cadEditando.value.codigo}`, { method: 'PATCH', body: { nome: cadNome.value } })
    } else {
      await api('/api/plataformas', { method: 'POST', body: { nome: cadNome.value } })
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
    <!-- O topo de Cadastros (components/CadastrosTopo.vue) com a fileira de Cadastros › Contas. -->
    <CadastrosTopo>
      <CadastrosContasAbas />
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
            <p v-if="ninguemUsa(itens, detalhes)" class="text-xs text-muted-foreground" data-aviso="livre">{{ ninguemUsa(itens, detalhes) }}</p>
          </template>
        </SelecaoLoteBarra>
      </template>
    </CadastrosTopo>

    <div v-if="error" class="rounded border border-destructive/50 bg-destructive/10 px-3 py-2 text-sm text-destructive flex items-center gap-2" role="alert">
      <AlertCircle class="h-4 w-4" /> {{ error }}
    </div>

    <SelecaoLoteResultado :selecao="selecao" class="max-w-3xl" />

    <!-- Tabela no padrão do tema (.tabela-padrao): caixinha | Nome (à esquerda) | Ordem (↑ ↓, só
         administrador). Moldura que rola por dentro com o cabeçalho parado (duas fileiras: 290px), na
         largura do Centro de custo e de Tipos (48rem): a barra de cima cabe numa linha só. -->
    <div class="rounded border-[0.75px] overflow-x-auto lg:overflow-auto lg:max-h-[max(240px,calc(100vh-290px))] max-w-3xl">
      <table class="tabela-padrao w-full table-fixed text-sm border-collapse">
        <colgroup>
          <col class="w-8" data-coluna="selecao" />
          <!-- M-783: no celular a coluna Símbolo estreita e o Trocar/Tirar/"(sem símbolo)" quebram linha (o Nome não some). -->
          <col :class="isAdmin ? 'w-[84px] sm:w-[190px]' : 'w-[84px] sm:w-[130px]'" data-coluna="simbolo" />
          <col />
          <col class="w-[96px]" data-coluna="ordem" />
        </colgroup>
        <thead class="sticky top-0 z-10">
          <tr>
            <th class="px-2 py-2" aria-label="Seleção"></th>
            <th class="px-2 py-2 text-left">Símbolo</th>
            <th class="px-2 py-2 text-left">Nome</th>
            <th class="px-2 py-2">Ordem</th>
          </tr>
        </thead>
        <tbody>
          <tr v-if="loading && !plataformas.length">
            <td colspan="4" class="text-center py-6 text-xs text-muted-foreground">
              <Loader2 class="inline h-4 w-4 animate-spin" /> carregando…
            </td>
          </tr>
          <tr v-else-if="!plataformas.length">
            <td colspan="4" class="text-center py-6 text-xs text-muted-foreground">Nenhuma plataforma.</td>
          </tr>
          <tr
            v-for="(p, i) in naOrdem"
            :key="p.codigo"
            class="h-8"
            :class="{ 'cursor-pointer': isAdmin }"
            :tabindex="isAdmin ? 0 : undefined"
            :data-plataforma="p.codigo"
            @click="abrirLinha(p)"
            @keydown.enter.self="abrirLinha(p)"
          >
            <td class="px-2 py-1 text-center" data-coluna="selecao" @click.stop>
              <SelecaoLoteCaixa :selecao="selecao" :item="p" />
            </td>
            <td class="px-2 py-1 text-left sm:whitespace-nowrap" data-coluna="simbolo" @click.stop>
              <span class="inline-flex flex-wrap items-center gap-x-1.5 gap-y-0.5 sm:flex-nowrap">
                <PlataformaSimbolo :plataforma="p.codigo" :simbolo="p.simbolo" :tamanho="22" decorativo />
                <span v-if="semSimbolo(p)" class="text-xs text-muted-foreground" data-aviso="sem-simbolo">(sem símbolo)</span>
                <template v-if="isAdmin">
                  <button
                    type="button"
                    class="text-xs text-primary hover:underline disabled:opacity-40"
                    :disabled="simboloSalvando !== null"
                    :aria-label="`Trocar o símbolo de ${p.nome}`"
                    data-acao="trocar-simbolo"
                    @click="escolherSimbolo(p)"
                  >
                    <Loader2 v-if="simboloSalvando === p.codigo" class="inline size-3 animate-spin" /> Trocar
                  </button>
                  <button
                    v-if="p.simbolo"
                    type="button"
                    class="text-xs text-muted-foreground hover:text-destructive hover:underline disabled:opacity-40"
                    :disabled="simboloSalvando !== null"
                    :aria-label="`Tirar o símbolo de ${p.nome} (volta ao desenho)`"
                    data-acao="tirar-simbolo"
                    @click="tirarSimbolo(p)"
                  >
                    Tirar
                  </button>
                </template>
              </span>
            </td>
            <td class="px-2 py-1 truncate text-left" data-coluna="nome">{{ p.nome }}</td>
            <td class="px-2 py-1 whitespace-nowrap" data-coluna="ordem" @click.stop>
              <template v-if="isAdmin">
                <button
                  type="button"
                  class="p-1 rounded hover:bg-muted disabled:opacity-30"
                  :disabled="i === 0 || movendo !== null"
                  :aria-label="`Subir ${p.nome}`"
                  title="Subir"
                  data-acao="subir"
                  @click="mover(p, 'subir')"
                >
                  <ArrowUp class="size-3.5" />
                </button>
                <button
                  type="button"
                  class="p-1 rounded hover:bg-muted disabled:opacity-30"
                  :disabled="i === naOrdem.length - 1 || movendo !== null"
                  :aria-label="`Descer ${p.nome}`"
                  title="Descer"
                  data-acao="descer"
                  @click="mover(p, 'descer')"
                >
                  <ArrowDown class="size-3.5" />
                </button>
              </template>
              <span v-else class="text-xs text-muted-foreground">{{ p.ordem }}</span>
            </td>
          </tr>
        </tbody>
      </table>
    </div>

    <!-- M-783: a escolha do arquivo do símbolo (uma para a tabela toda; "Trocar" diz de qual plataforma). -->
    <input
      v-if="isAdmin"
      ref="arquivoSimbolo"
      type="file"
      accept="image/png,image/jpeg,image/svg+xml,.png,.jpg,.jpeg,.svg"
      class="hidden"
      data-campo="arquivo-simbolo"
      @change="aoEscolherSimbolo"
    />

    <!-- + Incluir e renomear: só o nome. O código sai do nome ao incluir e nunca muda. -->
    <div
      v-if="cadAberto"
      class="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4"
      data-janela="cadastro"
      @click.self="fecharCadastro"
    >
      <div class="w-full max-w-sm rounded-lg border border-border bg-background p-4 shadow-xl space-y-3">
        <div class="flex items-center justify-between">
          <h3 class="font-semibold text-sm">{{ cadEditando ? 'Editar plataforma' : 'Nova plataforma' }}</h3>
          <button class="p-1 hover:bg-muted rounded" title="Fechar" @click="fecharCadastro"><X class="h-4 w-4" /></button>
        </div>
        <div v-if="cadErro" class="rounded border border-destructive/50 bg-destructive/10 px-3 py-2 text-xs text-destructive flex items-center gap-2" role="alert">
          <AlertCircle class="h-3.5 w-3.5 shrink-0" /> {{ cadErro }}
        </div>
        <label class="block text-xs text-muted-foreground">
          Nome
          <input
            v-model="cadNome"
            type="text"
            maxlength="40"
            placeholder="ex.: Mercado Pago"
            class="mt-1 w-full text-sm border rounded px-2 py-1 bg-background text-foreground"
            data-campo="cadastro-nome"
            @keydown.enter="salvarCadastro"
          />
        </label>
        <p v-if="cadEditando" class="text-xs text-muted-foreground" data-aviso="codigo">Código: {{ cadEditando.codigo }} (não muda).</p>
        <div class="flex justify-end gap-2">
          <Button size="sm" variant="ghost" @click="fecharCadastro">Cancelar</Button>
          <Button size="sm" :disabled="cadSalvando" data-acao="salvar-cadastro" @click="salvarCadastro">
            <Loader2 v-if="cadSalvando" class="size-4 mr-1 animate-spin" /> Salvar
          </Button>
        </div>
      </div>
    </div>
  </div>
</template>
