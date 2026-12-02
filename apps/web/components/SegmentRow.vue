<script setup lang="ts">
import { Check, ChevronDown, ChevronRight, Loader2, Plus, Trash2, X } from 'lucide-vue-next'

// Condição Especial (ex-"Datas Especiais"): exceção em que a margem baixa não
// trava pedidos do segmento (nem dos subsegmentos) — por período (data do
// pedido), nome do produto contém e/ou SKU contém. min_margin em fração
// (-0.15 = -15%); null = aprova qualquer margem.
type SpecialDate = {
  id: string
  segment_id: string
  date_start: string | null
  date_end: string | null
  nome_contem: string | null
  sku_contem: string | null
  min_margin: string | null
}

type Segment = {
  id: string
  user_id: string | null
  parent_id: string | null
  name: string
  slug: string
  sort_order: number
  active: boolean
  min_margin: string | null
  altura: string | null
  largura: string | null
  comprimento: string | null
  peso: string | null
  duimp_padrao: string | null
  special_dates: SpecialDate[]
  created_at: string
  updated_at: string
}
type TreeNode = Segment & { children: TreeNode[] }
type DimField = 'altura' | 'largura' | 'comprimento' | 'peso'
type EditField = 'name' | 'min_margin' | DimField | 'duimp_padrao'
type Editing = { id: string; field: EditField } | null

const dimFields: DimField[] = ['altura', 'largura', 'comprimento', 'peso']

const props = defineProps<{
  node: TreeNode
  depth: number
  expanded: Set<string>
  editing: Editing
  editValue: string
  flashed: Set<string>
  canEdit: boolean
  canDelete: boolean
  addingUnder: string | null | undefined
  newName: string
  adding: boolean
  setEditInputRef: (el: any) => void
  // DUIMP padrão herdada do pai (o mais perto com texto) — o subsegmento vazio
  // usa esse texto na nota (0488).
  duimpHerdada?: string | null
}>()

const emit = defineEmits<{
  (e: 'toggle', id: string): void
  (e: 'start-edit', node: Segment, field: EditField): void
  (e: 'commit-edit'): void
  (e: 'cancel-edit'): void
  (e: 'update:edit-value', v: string): void
  (e: 'toggle-active', node: Segment): void
  (e: 'open-add', parentId: string | null): void
  (e: 'close-add'): void
  (e: 'submit-add'): void
  (e: 'update:new-name', v: string): void
  (e: 'remove', node: Segment, depth: number): void
  (e: 'open-special', node: Segment): void
}>()

function isOpen(id: string) { return props.expanded.has(id) }
function isEditing(id: string, f: EditField) { return props.editing?.id === id && props.editing?.field === f }
function isFlashed(id: string, f: string) { return props.flashed.has(`${id}::${f}`) }
const hasChildren = computed(() => props.node.children.length > 0)
const open = computed(() => isOpen(props.node.id))

// "01/09–15/09" (ano só quando difere do atual: "28/12/25–05/01/26");
// dia único vira uma data só ("01/09") — chip curto p/ coluna padrão w-28.
function fmtRange(sd: SpecialDate): string {
  if (!sd.date_start || !sd.date_end) return ''
  const cur = String(new Date().getFullYear())
  const f = (iso: string) => {
    const [y, m, d] = iso.split('-')
    return y === cur ? `${d}/${m}` : `${d}/${m}/${y!.slice(2)}`
  }
  if (sd.date_start === sd.date_end) return f(sd.date_start)
  return `${f(sd.date_start)}–${f(sd.date_end)}`
}
// Chip curto: "01/09–15/09 · nome:M3 · sku:a001 · ≥6%".
function fmtCond(sd: SpecialDate): string {
  const partes: string[] = []
  const r = fmtRange(sd)
  if (r) partes.push(r)
  if (sd.nome_contem) partes.push(`nome:${sd.nome_contem}`)
  if (sd.sku_contem) partes.push(`sku:${sd.sku_contem}`)
  return partes.join(' · ')
}
function fmtRegra(sd: SpecialDate): string {
  if (sd.min_margin === null) return 'aprova tudo'
  const pct = (Number(sd.min_margin) * 100).toFixed(2).replace(/\.?0+$/, '')
  return `≥${pct}%`
}
// Período encerrado some do painel no dia seguinte (10/09); o worker apaga
// de vez 30 dias depois. Sem período nunca expira.
function vigente(sd: SpecialDate): boolean {
  if (!sd.date_end) return true
  const hoje = new Date().toLocaleDateString('en-CA', { timeZone: 'America/Sao_Paulo' })
  return sd.date_end >= hoje
}
function vigentes(n: Segment): SpecialDate[] {
  return n.special_dates.filter(vigente)
}
// Até 2 condições: chips; acima disso, um chip só com a contagem (10/09:
// dezenas de SKUs por segmento viravam uma coluna de rolagem na tabela).
const MAX_CHIPS = 2

// DUIMP padrão (0488, Eduardo 16/11/2026): vai na nota/etiqueta do produto que
// não tem DUIMP na Importação. Vazio → herda do pai (mostrado em cinza).
// M-74 (26/11/2026): o produto pode ter a DUIMP padrão dele (Produtos 2), que vem
// antes da do segmento.
const duimpValendo = computed(() => props.node.duimp_padrao || props.duimpHerdada || null)
</script>

<template>
  <tr class="hover:bg-accent/30">
    <!-- name + indent + chevron -->
    <td
      class="border border-border px-3 py-1.5 text-sm cursor-pointer"
      :class="{
        'ring-2 ring-blue-500 ring-inset bg-background': isEditing(node.id, 'name'),
        'bg-emerald-50 dark:bg-emerald-900/20': isFlashed(node.id, 'name'),
      }"
      :style="{ paddingLeft: `${12 + depth * 20}px` }"
      @click="!isEditing(node.id, 'name') && emit('start-edit', node, 'name')"
    >
      <div class="flex items-center gap-1.5">
        <button
          v-if="hasChildren"
          class="p-0.5 hover:bg-muted rounded shrink-0"
          @click.stop="emit('toggle', node.id)"
        >
          <ChevronDown v-if="open" class="h-3.5 w-3.5" />
          <ChevronRight v-else class="h-3.5 w-3.5" />
        </button>
        <span v-else class="w-4 shrink-0" />

        <input
          v-if="isEditing(node.id, 'name')"
          :ref="setEditInputRef"
          :value="editValue"
          type="text"
          class="flex-1 text-sm bg-transparent outline-none"
          @input="(e: any) => emit('update:edit-value', e.target.value)"
          @blur="emit('commit-edit')"
          @keydown.enter.prevent="emit('commit-edit')"
          @keydown.escape.prevent="emit('cancel-edit')"
        />
        <span v-else class="flex-1" :class="{ 'opacity-50': !node.active, 'font-semibold': depth === 0 }">
          {{ node.name }}
        </span>

        <span v-if="depth === 0" class="text-[10px] uppercase tracking-wider text-muted-foreground shrink-0">raiz</span>
      </div>
    </td>

    <!-- min_margin (subtypes only) -->
    <td
      class="border border-border px-3 py-1.5 text-xs text-right cursor-pointer"
      :class="{
        'ring-2 ring-blue-500 ring-inset bg-background': isEditing(node.id, 'min_margin'),
        'bg-emerald-50 dark:bg-emerald-900/20': isFlashed(node.id, 'min_margin'),
      }"
      @click="depth > 0 && !isEditing(node.id, 'min_margin') && emit('start-edit', node, 'min_margin')"
    >
      <input
        v-if="isEditing(node.id, 'min_margin')"
        :ref="setEditInputRef"
        :value="editValue"
        type="number"
        step="0.1"
        placeholder="%"
        class="w-full text-xs bg-transparent outline-none text-right"
        @input="(e: any) => emit('update:edit-value', e.target.value)"
        @blur="emit('commit-edit')"
        @keydown.enter.prevent="emit('commit-edit')"
        @keydown.escape.prevent="emit('cancel-edit')"
      />
      <span v-else-if="depth === 0" class="text-muted-foreground">—</span>
      <span v-else-if="node.min_margin === null" class="text-muted-foreground italic">—</span>
      <span
        v-else
        :class="Number(node.min_margin) < 0 ? 'text-red-600 font-semibold' : ''"
      >
        {{ (Number(node.min_margin) * 100).toFixed(2).replace(/\.?0+$/, '') }}%
      </span>
    </td>

    <!-- Condição Especial: exceções da margem (segmento + subsegmentos) por
         período, nome e/ou SKU. Clique abre o modal de gerenciamento na página. -->
    <td
      class="border border-border px-2 py-1.5 text-xs"
      :class="canEdit ? 'cursor-pointer hover:bg-amber-50/60 dark:hover:bg-amber-900/10' : ''"
      :title="canEdit ? 'Gerenciar condições especiais' : undefined"
      @click="canEdit && emit('open-special', node)"
    >
      <div class="flex flex-wrap items-center gap-1">
        <template v-if="vigentes(node).length <= MAX_CHIPS">
          <span
            v-for="sd in vigentes(node)"
            :key="sd.id"
            class="inline-flex items-center rounded bg-amber-100 dark:bg-amber-900/40 px-1.5 py-0.5 text-[10px] font-medium text-amber-800 dark:text-amber-300"
          >
            {{ fmtCond(sd) }} · {{ fmtRegra(sd) }}
          </span>
        </template>
        <span
          v-else
          class="inline-flex items-center rounded bg-amber-100 dark:bg-amber-900/40 px-1.5 py-0.5 text-[10px] font-medium text-amber-800 dark:text-amber-300"
          :title="vigentes(node).slice(0, 8).map((sd) => `${fmtCond(sd)} · ${fmtRegra(sd)}`).join('\n') + (vigentes(node).length > 8 ? '\n…' : '')"
        >
          {{ vigentes(node).length }} condições
        </span>
        <!-- Vazio: "—" padrão como as outras colunas (pedido do Eduardo,
             01/09) — o clique na célula continua abrindo o modal. -->
        <span v-if="!vigentes(node).length" class="text-muted-foreground">—</span>
      </div>
    </td>

    <!-- dimensions: altura, largura, comprimento, peso (subtypes only) -->
    <td
      v-for="f in dimFields"
      :key="f"
      class="border border-border px-3 py-1.5 text-xs text-right cursor-pointer"
      :class="{
        'ring-2 ring-blue-500 ring-inset bg-background': isEditing(node.id, f),
        'bg-emerald-50 dark:bg-emerald-900/20': isFlashed(node.id, f),
      }"
      @click="depth > 0 && !isEditing(node.id, f) && emit('start-edit', node, f)"
    >
      <input
        v-if="isEditing(node.id, f)"
        :ref="setEditInputRef"
        :value="editValue"
        type="number"
        step="0.001"
        min="0"
        class="w-full text-xs bg-transparent outline-none text-right"
        @input="(e: any) => emit('update:edit-value', e.target.value)"
        @blur="emit('commit-edit')"
        @keydown.enter.prevent="emit('commit-edit')"
        @keydown.escape.prevent="emit('cancel-edit')"
      />
      <span v-else-if="depth === 0" class="text-muted-foreground">—</span>
      <span v-else-if="node[f] === null" class="text-muted-foreground italic">—</span>
      <span v-else>{{ Number(node[f]).toString() }}</span>
    </td>

    <!-- DUIMP padrão (raiz e subsegmentos) -->
    <td
      class="border border-border px-3 py-1.5 text-xs max-w-64"
      :class="{
        'cursor-pointer': canEdit,
        'ring-2 ring-blue-500 ring-inset bg-background': isEditing(node.id, 'duimp_padrao'),
        'bg-emerald-50 dark:bg-emerald-900/20': isFlashed(node.id, 'duimp_padrao'),
      }"
      :title="duimpValendo ? `Vai na nota quando o produto não tem DUIMP na Importação nem DUIMP padrão própria (cadastro do produto na tela Estoque):\n${duimpValendo}` : (canEdit ? 'Clique para escrever a DUIMP/mensagem do segmento' : undefined)"
      @click="!isEditing(node.id, 'duimp_padrao') && emit('start-edit', node, 'duimp_padrao')"
    >
      <input
        v-if="isEditing(node.id, 'duimp_padrao')"
        :ref="setEditInputRef"
        :value="editValue"
        type="text"
        maxlength="75"
        placeholder="ex.: produto importado pela duimp 26BR…"
        class="w-full text-xs bg-transparent outline-none"
        @input="(e: any) => emit('update:edit-value', e.target.value)"
        @blur="emit('commit-edit')"
        @keydown.enter.prevent="emit('commit-edit')"
        @keydown.escape.prevent="emit('cancel-edit')"
      />
      <span v-else-if="node.duimp_padrao" class="block truncate">{{ node.duimp_padrao }}</span>
      <span v-else-if="duimpHerdada" class="block truncate text-muted-foreground italic">↳ {{ duimpHerdada }}</span>
      <span v-else class="text-muted-foreground">—</span>
    </td>

    <!-- active -->
    <td class="border border-border px-3 py-1.5 text-center">
      <button
        v-if="canEdit"
        class="px-2 py-0.5 rounded text-[11px] font-medium"
        :class="node.active
          ? 'bg-emerald-100 dark:bg-emerald-900/40 text-emerald-700 dark:text-emerald-300'
          : 'bg-muted text-muted-foreground'"
        :disabled="!canEdit"
        @click="emit('toggle-active', node)"
      >
        {{ node.active ? 'ativo' : 'inativo' }}
      </button>
      <span v-else class="text-[11px]" :class="node.active ? 'text-emerald-600' : 'text-muted-foreground'">
        {{ node.active ? 'sim' : 'não' }}
      </span>
    </td>

    <!-- actions -->
    <td class="border border-border px-1 py-1 text-center">
      <div class="flex items-center gap-1 justify-center">
        <button
          v-if="canEdit"
          class="p-1 text-blue-600 hover:bg-blue-50 dark:hover:bg-blue-900/30 rounded"
          title="Adicionar subsegmento"
          @click="emit('open-add', node.id)"
        >
          <Plus class="h-3.5 w-3.5" />
        </button>
        <button
          v-if="canDelete"
          class="p-1 text-destructive hover:bg-destructive/10 rounded"
          :title="`Excluir ${node.name}`"
          @click="emit('remove', node, depth)"
        >
          <Trash2 class="h-3.5 w-3.5" />
        </button>
      </div>
    </td>
  </tr>

  <!-- add child inline -->
  <tr v-if="addingUnder === node.id" class="bg-blue-50/40 dark:bg-blue-900/10">
    <td class="border border-border px-3 py-1.5" :style="{ paddingLeft: `${32 + depth * 20}px` }">
      <input
        id="seg-new-input"
        :value="newName"
        type="text"
        :placeholder="`Subsegmento de ${node.name}`"
        class="w-full text-sm border rounded px-2 py-1 bg-background"
        @input="(e: any) => emit('update:new-name', e.target.value)"
        @keydown.enter="emit('submit-add')"
        @keydown.escape="emit('close-add')"
      />
    </td>
    <td class="border border-border text-xs text-muted-foreground px-3 text-right">—</td>
    <td class="border border-border text-xs text-muted-foreground px-3">—</td>
    <td v-for="f in dimFields" :key="f" class="border border-border text-xs text-muted-foreground px-3 text-right">—</td>
    <td class="border border-border text-xs text-muted-foreground px-3">—</td>
    <td class="border border-border text-xs text-muted-foreground px-3 text-center">—</td>
    <td class="border border-border px-1 py-1 text-center">
      <div class="flex gap-0.5 justify-center">
        <button class="p-1 text-emerald-600 hover:bg-emerald-50 dark:hover:bg-emerald-900/30 rounded" :disabled="adding" @click="emit('submit-add')">
          <Loader2 v-if="adding" class="h-3.5 w-3.5 animate-spin" />
          <Check v-else class="h-3.5 w-3.5" />
        </button>
        <button class="p-1 text-destructive hover:bg-destructive/10 rounded" @click="emit('close-add')">
          <X class="h-3.5 w-3.5" />
        </button>
      </div>
    </td>
  </tr>

  <!-- recursive children -->
  <template v-if="open">
    <SegmentRow
      v-for="child in node.children"
      :key="child.id"
      :node="child"
      :depth="depth + 1"
      :expanded="expanded"
      :editing="editing"
      :edit-value="editValue"
      :flashed="flashed"
      :can-edit="canEdit"
      :can-delete="canDelete"
      :adding-under="addingUnder"
      :new-name="newName"
      :adding="adding"
      :set-edit-input-ref="setEditInputRef"
      :duimp-herdada="duimpValendo"
      @toggle="(id: string) => emit('toggle', id)"
      @start-edit="(n: any, f: any) => emit('start-edit', n, f)"
      @commit-edit="emit('commit-edit')"
      @cancel-edit="emit('cancel-edit')"
      @update:edit-value="(v: string) => emit('update:edit-value', v)"
      @toggle-active="(n: any) => emit('toggle-active', n)"
      @open-add="(pid: any) => emit('open-add', pid)"
      @close-add="emit('close-add')"
      @submit-add="emit('submit-add')"
      @update:new-name="(v: string) => emit('update:new-name', v)"
      @remove="(n: any, d: number) => emit('remove', n, d)"
      @open-special="(n: any) => emit('open-special', n)"
    />
  </template>
</template>
