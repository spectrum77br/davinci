<script setup lang="ts">
// Cadastros › Marketing › Redes sociais (M-720, 10/12/2026, Prévia 133): o cadastro das redes. Cada
// rede ligada é uma coluna da Marcas x redes sociais (/cadastros/redes-sociais), na ordem daqui; o
// nome daqui é o título da coluna. Começa com as 6 de antes (Instagram, Facebook, X (Twitter), TikTok,
// YouTube, Shopee Vídeo), na ordem e com os nomes de antes; rede nova entra no fim.
// Regras (servidor: routers/redes_sociais_cadastro.py + services/redes_sociais_cadastro.py):
//  - renomear troca só o nome: o código da rede (o que as contas guardam) nunca muda, então as contas,
//    a publicação e o Atendimento seguem iguais;
//  - rede nova só guarda contas: não conecta nem publica (o robô de postagem, os tokens, a Shopee
//    Vídeo e o Atendimento continuam só nas 6 de antes);
//  - a lixeira só DESLIGA (nunca apaga) e avisa antes quantas contas usam a rede. Desligada, a rede sai
//    desta lista e do Incluir da Marcas x redes sociais; a coluna fica lá, marcada "desligada",
//    enquanto houver conta, e o robô continua publicando nessas contas. Incluir de novo o mesmo nome
//    religa a rede, com o código e as contas de antes.
// Quem vê, inclui, renomeia e exclui: a mesma permissão da Marcas x redes sociais (`redes_sociais`:
// ver / editar / excluir). Prefixo próprio da API (/api/redes-sociais-cadastro).
// Formato dos cadastros simples (molde: Estoque › Cor): barra Layout | Excel | Atualizar | + Incluir
// e, à direita, a peça da M-550 (Selecionar todos | lixeira | "6 redes sociais · 0 selecionadas");
// caixinha na frente de cada linha, coluna Nome; clicar na linha abre a janela de editar.
// M-856 (Prévia 152, 13/12/2026): coluna Símbolo antes do Nome, igual à do cadastro Plataforma (M-783),
// com a peça comum SimboloTrocarTirar: a imagem 22×22 e, para quem edita (a permissão do + Incluir),
// "Trocar" e, só com imagem própria, "Tirar". Sem símbolo: "—" + "Trocar" (o desenho inicial das 6 é
// carga do servidor, M-855; nada fixo aqui). Trocar/Tirar não abrem a janela. As linhas em A–Z pelo
// Nome, só nesta tela e no Excel: o GET e o campo `ordem` não mudam (as colunas da Marcas x redes
// sociais seguem o cadastro, M-720).
import { computed, ref } from 'vue'
import { AlertCircle, ChevronDown, Download, Loader2, Plus, RefreshCw, X } from 'lucide-vue-next'
import { PopoverContent, PopoverPortal, PopoverRoot, PopoverTrigger } from 'reka-ui'
import { numeroLote, rotaDeLote, useSelecaoLote } from '~/composables/useSelecaoLote'
import { isoToday } from '~/lib/date'

definePageMeta({
  path: '/cadastros/redes-sociais-cadastro',
  middleware: ['permission'],
  permission: { resource: 'redes_sociais', action: 'view' },
})

// A ajuda da tela (o "?" do topo).
useAjuda({
  titulo: 'Cadastros',
  conteudo: [
    {
      titulo: 'Como ler a tabela',
      itens: [
        { termo: 'Redes sociais', texto: 'cada rede é uma coluna da aba Marcas x redes sociais, com este nome. Aqui ficam em ordem alfabética.' },
        { termo: 'Símbolo', texto: 'a imagem da rede. Trocar envia outra (PNG, JPG ou SVG até 200 KB); Tirar apaga a enviada. Não abre a janela de editar.' },
        { termo: 'Renomear', texto: 'clique na linha. Muda só o nome: as contas das marcas e a publicação continuam iguais.' },
        { termo: 'Rede nova', texto: 'entra no lugar dela pelo nome e vira coluna na Marcas x redes sociais (no fim). Ela só guarda as contas: não conecta nem publica.' },
      ],
    },
    {
      titulo: 'Barra de botões',
      itens: [
        { termo: 'Layout', texto: 'filtra as linhas pelo Nome (Marcar todas · Limpar). Com filtro ligado, o botão fica cheio.' },
        { termo: 'Excel', texto: 'baixa o Nome de todas as redes sociais ligadas, em ordem alfabética.' },
        { termo: 'Atualizar', texto: 'busca a lista de novo (e limpa a seleção).' },
        { termo: '+ Incluir', texto: 'rede nova, pelo nome. O nome de uma rede excluída a traz de volta, com as contas dela.' },
        { termo: 'Lixeira', texto: 'mostra antes quantas contas usam cada rede e só a desliga: nada é apagado. A coluna fica na Marcas x redes sociais, marcada "desligada", enquanto tiver conta.' },
      ],
    },
  ],
})

// M-856: `simbolo` = o endereço da imagem da rede (M-855), com ?v= quando muda; sem imagem, null.
type Rede = { id: string; codigo: string; nome: string; ordem: number; ativo: boolean; contas: number; conecta: boolean; religada?: boolean; simbolo?: string | null }
const ROTA = '/api/redes-sociais-cadastro'
// M-856: a rota do símbolo de uma rede (M-855): PUT (multipart, `file`) troca, DELETE tira.
const rotaSimbolo = (r: Rede) => `${ROTA}/${r.id}/simbolo`

const { api } = useApi()
const canEdit = useCan('redes_sociais', 'edit')
const canDelete = useCan('redes_sociais', 'delete')
const SEM_PERMISSAO = 'Sem permissão'

const redes = ref<Rede[]>([])
// `lido` = a última leitura deu certo.
const lido = ref(false)
const carregando = ref(false)
const erro = ref<string | null>(null)
// O aviso verde depois de incluir (ex.: a rede excluída que voltou).
const aviso = ref<string | null>(null)

const az = (a: string, b: string) => a.localeCompare(b, 'pt-BR', { sensitivity: 'base' })

// A frase do servidor (detail.mensagem); a falta de permissão, em frase de gente; senão, o código.
function msgErro(e: any): string {
  const d = e?.data?.detail
  if (typeof d === 'string') return d
  if (d?.code === 'forbidden') return 'Você não tem permissão para esta tela.'
  return d?.mensagem || d?.message || d?.code || e?.message || 'erro'
}

async function carregar() {
  carregando.value = true
  erro.value = null
  try {
    const r = await api<Rede[]>(ROTA)
    // M-856: em A–Z pelo Nome (só aqui; o servidor segue na ordem das colunas da Marcas x redes sociais).
    redes.value = Array.isArray(r) ? [...r].sort((a, b) => az(a.nome, b.nome)) : []
    lido.value = true
  } catch (e: any) {
    lido.value = false
    erro.value = msgErro(e)
  } finally {
    carregando.value = false
  }
}

// ── Layout ▾: o filtro por Nome ───────────────────────────────────────
// Guarda as desmarcadas (tudo marcado = sem filtro; rede nova entra marcada). Só na tela.
const desmarcadas = ref<string[]>([])
const opcoesNome = computed(() => [...new Set(redes.value.map((r) => r.nome))].sort(az))
const marcado = (nome: string) => !desmarcadas.value.includes(nome)
function alternarNome(nome: string, marcar: boolean) {
  const resto = desmarcadas.value.filter((n) => n !== nome)
  desmarcadas.value = marcar ? resto : [...resto, nome]
}
function marcarNomes(marcar: boolean) {
  desmarcadas.value = marcar ? [] : [...opcoesNome.value]
}
const filtroLigado = computed(() => opcoesNome.value.some((n) => !marcado(n)))
const visiveis = computed(() => redes.value.filter((r) => marcado(r.nome)))

// ── Seleção e lixeira (a peça da M-550) ───────────────────────────────
// A lixeira só DESLIGA: a janela mostra, de cada rede, o aviso do servidor ("2 contas usam esta rede;
// ela será desligada, nada é apagado") e o Excluir só liga quando ele chega.
const rotaLote = rotaDeLote<Rede>({ api, url: `${ROTA}/excluir-varios`, idDe: (r) => r.id })
function fraseLote(itens: Rede[]): string {
  if (itens.length === 1) return `Excluir “${itens[0].nome}”?`
  return `Excluir as ${numeroLote(itens.length)} redes sociais marcadas?`
}
const selecao = useSelecaoLote<Rede>({
  itens: visiveis,
  idDe: (r) => r.id,
  nomeDe: (r) => r.nome,
  singular: 'rede social',
  plural: 'redes sociais',
  genero: 'a',
  limparAo: [() => desmarcadas.value.join('\n')],
  excluir: {
    pode: canDelete,
    dica: SEM_PERMISSAO,
    detalhe: rotaLote.detalhe,
    lote: rotaLote.lote,
    frase: (itens) => fraseLote(itens),
    verbo: 'desligad',
  },
  aoTerminar: () => carregar(),
})
function atualizar() {
  selecao.limpar()
  aviso.value = null
  return carregar()
}

// ── Excel ─────────────────────────────────────────────────────────────
// Todas as redes ligadas (com ou sem filtro), em A–Z pelo Nome (M-856), no .csv das outras abas de
// Cadastros (vírgula, tudo entre aspas, BOM para os acentos).
function baixarExcel() {
  if (!redes.value.length) return
  const linhasCsv = [['Nome'], ...redes.value.map((r) => [r.nome])]
  const csv = linhasCsv.map((l) => l.map((v) => `"${String(v).replace(/"/g, '""')}"`).join(',')).join('\n')
  const blob = new Blob(['﻿' + csv], { type: 'text/csv;charset=utf-8' })
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = `cadastros-redes-sociais-${isoToday()}.csv`
  a.click()
  URL.revokeObjectURL(url)
}

// ── + Incluir e editar (a janela do nome) ─────────────────────────────
const cadAberto = ref(false)
const cadEditando = ref<Rede | null>(null)
const cadNome = ref('')
const cadErro = ref<string | null>(null)
const cadSalvando = ref(false)

function abrirCadastro(r: Rede | null = null) {
  if (!canEdit.value) return
  cadAberto.value = true
  cadEditando.value = r
  cadNome.value = r?.nome ?? ''
  cadErro.value = null
}
function fecharCadastro() {
  if (cadSalvando.value) return
  cadAberto.value = false
  cadEditando.value = null
}
// Clicar na linha (menos a caixinha) abre a janela de editar; sem permissão, nada.
function abrirLinha(r: Rede) {
  abrirCadastro(r)
}

async function salvarCadastro() {
  // O Enter no campo chega aqui mesmo com o Salvar desligado: sem isto, Enter duas vezes manda duas vezes.
  if (cadSalvando.value) return
  if (!cadNome.value.trim()) {
    cadErro.value = 'Digite o nome da rede social.'
    return
  }
  cadSalvando.value = true
  cadErro.value = null
  try {
    if (cadEditando.value) {
      await api(`${ROTA}/${cadEditando.value.id}`, { method: 'PATCH', body: { nome: cadNome.value } })
      aviso.value = null
    } else {
      const nova = await api<Rede>(ROTA, { method: 'POST', body: { nome: cadNome.value } })
      aviso.value = nova?.religada ? `“${nova.nome}” voltou, com as contas que já tinha.` : null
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

// ── Símbolo (M-856): Trocar e Tirar pela peça comum ──────────────────
// Deu certo: relê a lista (a imagem nova na hora). Recusa: o aviso vermelho de cima; a antiga fica.
const simboloOcupado = ref(false)
function aoMudarSimbolo() {
  erro.value = null
  return carregar()
}
function aoRecusarSimbolo(mensagem: string) {
  erro.value = mensagem
}

await carregar()
</script>

<template>
  <div class="space-y-4 lg:-mb-[3px]">
    <!-- O topo de Cadastros: o título, as três fileiras (Cadastros › Marketing › Redes sociais) e a barra. -->
    <CadastrosTopo>
      <CadastrosSubAbas />
      <!-- Layout | Excel | Atualizar | + Incluir (btn btn-sm h-7 py-0), da esquerda, como Estoque › Cor.
           + Incluir branco; sem a permissão de editar, desligado com a dica. À direita, a peça da M-550
           (Selecionar todos | lixeira | "6 redes sociais · 0 selecionadas" ×), terminando na borda da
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
          :disabled="!redes.length"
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
          :disabled="!canEdit"
          :title="canEdit ? undefined : SEM_PERMISSAO"
          data-acao="incluir"
          @click="abrirCadastro()"
        >
          <Plus class="size-4 mr-1" /> Incluir
        </button>
        <SelecaoLoteBarra :selecao="selecao" class="mr-[max(0px,calc(100%_-_48rem))]">
          <template #janela>
            <p class="text-xs text-amber-800 dark:text-amber-300" data-aviso="so-desliga">
              Excluir só desliga: a rede sai daqui e do Incluir da Marcas x redes sociais. As contas das marcas
              ficam (a coluna fica marcada “desligada” enquanto tiver conta) e a publicação delas continua.
            </p>
          </template>
        </SelecaoLoteBarra>
      </template>
    </CadastrosTopo>

    <div v-if="erro" class="max-w-3xl rounded border border-destructive/50 bg-destructive/10 px-3 py-2 text-sm text-destructive flex items-center gap-2" role="alert">
      <AlertCircle class="h-4 w-4 shrink-0" /> {{ erro }}
    </div>
    <div v-if="aviso" class="max-w-3xl rounded border border-emerald-300 bg-emerald-50 dark:bg-emerald-900/15 px-3 py-2 text-xs text-emerald-800 dark:text-emerald-300" data-aviso="religada">
      {{ aviso }}
    </div>

    <!-- O fim da lixeira: "2 desligadas" e, em vermelho, as recusadas com o motivo. -->
    <SelecaoLoteResultado :selecao="selecao" class="max-w-3xl" />

    <!-- Tabela no padrão do tema (.tabela-padrao), uma moldura só, de 48rem. A partir de 1024px rola por
         dentro, com o cabeçalho preso (três fileiras de abas: 340px). Na frente, a caixinha de seleção
         (32px, cabeçalho vazio); depois o Símbolo (M-856, à esquerda) e o Nome, à esquerda. As linhas
         em A–Z pelo Nome. Clicar na linha (Tab até ela e Enter) abre a janela de editar; o Trocar e o
         Tirar do Símbolo, não. -->
    <div class="rounded border-[0.75px] overflow-x-auto lg:overflow-auto lg:max-h-[max(240px,calc(100vh-340px))] max-w-3xl" data-tabela-redes>
      <table class="tabela-padrao w-full border-collapse">
        <colgroup>
          <col class="w-8" data-coluna="selecao" />
          <col :class="canEdit ? 'w-[150px]' : 'w-[84px]'" data-coluna="simbolo" />
          <col data-coluna="nome" />
        </colgroup>
        <thead class="sticky top-0 z-10">
          <tr>
            <th class="h-[34px] w-8 px-2 py-[5px]" aria-label="Seleção" data-coluna="selecao"></th>
            <th class="h-[34px] whitespace-nowrap px-2 py-[5px] text-left" data-coluna="simbolo">Símbolo</th>
            <th class="h-[34px] whitespace-nowrap px-2 py-[5px] text-left" data-coluna="nome">Nome</th>
          </tr>
        </thead>
        <tbody>
          <tr v-if="!visiveis.length">
            <td colspan="3" class="py-6 text-center text-muted-foreground">
              <Loader2 v-if="carregando" class="inline h-4 w-4 animate-spin" />
              {{ carregando ? 'Carregando...' : lido && !redes.length ? 'Nenhuma rede social' : 'Nenhuma linha' }}
            </td>
          </tr>
          <tr
            v-for="r in visiveis"
            :key="r.id"
            :class="{ 'cursor-pointer': canEdit }"
            :tabindex="canEdit ? 0 : undefined"
            :data-linha="r.codigo"
            @click="abrirLinha(r)"
            @keydown.enter.self="abrirLinha(r)"
          >
            <td class="h-[34px] w-8 px-2 py-0 text-center" data-coluna="selecao" @click.stop>
              <SelecaoLoteCaixa :selecao="selecao" :item="r" />
            </td>
            <td class="h-[34px] whitespace-nowrap px-2 py-0 text-left" data-celula="simbolo">
              <SimboloTrocarTirar
                :src="r.simbolo"
                :proprio="!!r.simbolo"
                :pode-editar="canEdit"
                :rota="rotaSimbolo(r)"
                :rotulo="`o símbolo de ${r.nome}`"
                :desligado="simboloOcupado"
                @ocupado="(sim: boolean) => (simboloOcupado = sim)"
                @trocou="aoMudarSimbolo"
                @tirou="aoMudarSimbolo"
                @erro="aoRecusarSimbolo"
              />
            </td>
            <td
              class="h-[34px] whitespace-nowrap px-2 py-0 text-left"
              data-celula="nome"
              :title="r.conecta ? undefined : 'Rede nova: só guarda as contas (não conecta nem publica)'"
            >{{ r.nome }}</td>
          </tr>
        </tbody>
      </table>
    </div>

    <!-- + Incluir e editar: só o nome (até 60 letras). Editar mostra que o código não muda. -->
    <div
      v-if="cadAberto"
      class="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4"
      data-janela="cadastro"
      @click.self="fecharCadastro"
    >
      <div class="w-full max-w-sm rounded-lg border border-border bg-background p-4 shadow-xl space-y-3">
        <div class="flex items-center justify-between">
          <h3 class="font-semibold text-sm">{{ cadEditando ? 'Editar rede social' : 'Nova rede social' }}</h3>
          <button class="p-1 hover:bg-muted rounded" title="Fechar" @click="fecharCadastro"><X class="h-4 w-4" /></button>
        </div>
        <div v-if="cadErro" class="rounded border border-destructive/50 bg-destructive/10 px-3 py-2 text-xs text-destructive flex items-center gap-2" data-aviso="erro">
          <AlertCircle class="h-3.5 w-3.5 shrink-0" /> {{ cadErro }}
        </div>
        <label class="block text-xs text-muted-foreground">
          Nome
          <input
            v-model="cadNome"
            type="text"
            maxlength="60"
            placeholder="ex.: Kwai"
            class="mt-1 w-full text-sm border rounded px-2 py-1 bg-background text-foreground"
            data-campo="cadastro-nome"
            @keydown.enter="salvarCadastro"
          />
        </label>
        <p class="text-xs text-muted-foreground" data-aviso="codigo">
          <template v-if="cadEditando">Muda só o nome (o título da coluna): as contas das marcas e a publicação continuam iguais.</template>
          <template v-else>Entra no fim, como coluna nova da Marcas x redes sociais. Rede nova só guarda as contas: não conecta nem publica.</template>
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
