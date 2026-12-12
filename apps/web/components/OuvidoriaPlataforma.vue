<script lang="ts">
// Rótulo + quadradinho de cor por plataforma, usado nas duas abas de
// Ouvidoria › Robôs. Fica aqui (e não em lib/) porque só a Ouvidoria usa o
// código curto ("ML") e a cor — as outras telas mostram o nome que vem do
// banco. Exportado pro `<select>` de plataforma da página reusar os nomes.
import { usePlataformas } from '~/composables/usePlataformas'

export type PlataformaInfo = { nome: string; curto: string; cor: string }

// O NOME (e o nome curto) vem do cadastro de Plataforma (M-779, 11/12/2026;
// Cadastros › Contas › Plataforma, `usePlataformas` — sem a leitura, as 11 de
// reserva): "ML" no chip da aba Robôs E na coluna de Ocorrências. O código
// continua a chave (o filtro compara o código). As cores ficam aqui (o
// cadastro não tem cor); a do cadastro sem cor usa o cinza de "desconhecida".
// Bling e "interno" não são marketplace: fixos.
const COR_DESCONHECIDA = 'bg-gray-400 dark:bg-gray-500'
const CORES: Record<string, string> = {
  ml: 'bg-yellow-400 ring-1 ring-yellow-500/70',
  shopee: 'bg-orange-600',
  tiktok: 'bg-black dark:bg-white',
  amazon: 'bg-amber-500',
  magalu: 'bg-sky-500',
}
export const PLATAFORMAS_FIXAS: Record<string, PlataformaInfo> = {
  bling: { nome: 'Bling', curto: 'Bling', cor: 'bg-emerald-500' },
  interno: { nome: 'interno', curto: 'interno', cor: COR_DESCONHECIDA },
}
// O texto de antes, para o código que aparece nos dados e saiu do cadastro.
const NOMES_DE_HOJE: Record<string, PlataformaInfo> = {
  ml: { nome: 'Mercado Livre', curto: 'ML', cor: CORES.ml },
  shopee: { nome: 'Shopee', curto: 'Shopee', cor: CORES.shopee },
  tiktok: { nome: 'TikTok', curto: 'TikTok', cor: CORES.tiktok },
  amazon: { nome: 'Amazon', curto: 'Amazon', cor: CORES.amazon },
  magalu: { nome: 'Magalu', curto: 'Magalu', cor: CORES.magalu },
}

// Plataforma desconhecida (código novo no backend, fora do cadastro): mostra o
// código cru com um quadradinho cinza em vez de quebrar.
export function plataformaInfo(codigo: string | null | undefined): PlataformaInfo {
  const cod = (codigo || '').trim().toLowerCase()
  if (PLATAFORMAS_FIXAS[cod]) return PLATAFORMAS_FIXAS[cod]
  const plataformas = usePlataformas()
  if (cod && plataformas.lista().some((p) => p.codigo === cod)) {
    const nome = plataformas.nome(cod)
    return { nome, curto: nome, cor: CORES[cod] || COR_DESCONHECIDA }
  }
  return NOMES_DE_HOJE[cod] ?? { nome: cod || '—', curto: cod || '—', cor: COR_DESCONHECIDA }
}

// A ordem do filtro Plataforma: a do cadastro, depois Bling e interno, por
// último as desconhecidas em A–Z. Só os códigos dados (o que aparece nos
// robôs e nas ocorrências).
export function ordemDasPlataformas(codigos: Iterable<string>): string[] {
  const tem = new Set([...codigos].map((c) => (c || '').trim().toLowerCase()).filter(Boolean))
  const doCadastro = usePlataformas().lista().map((p) => p.codigo).filter((c) => !PLATAFORMAS_FIXAS[c])
  const fixas = Object.keys(PLATAFORMAS_FIXAS)
  const fora = [...tem].filter((c) => !doCadastro.includes(c) && !fixas.includes(c)).sort((a, b) => a.localeCompare(b))
  return [...doCadastro, ...fixas, ...fora].filter((c) => tem.has(c))
}
</script>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'

const props = withDefaults(defineProps<{
  codigo: string | null | undefined
  // "ML" em vez de "Mercado Livre" — pra coluna Plataformas da aba Robôs,
  // onde cabem 4 numa célula.
  curto?: boolean
  // Com borda (chip), como na aba Robôs; sem borda é texto corrido (aba
  // Ocorrências).
  caixa?: boolean
}>(), { curto: false, caixa: false })

const info = computed(() => plataformaInfo(props.codigo))
// M-779 (achado da M-764, usePlataformas): o servidor desenha com a lista de reserva e a hidratação não corrige o
// `title` nem a `class`; depois de montado, o chip é desenhado de novo com a lista do cadastro.
const montado = ref(false)
onMounted(() => { montado.value = true })
</script>

<template>
  <span
    :key="montado ? 'cliente' : 'servidor'"
    class="inline-flex items-center gap-1.5 whitespace-nowrap"
    :class="caixa ? 'rounded border px-1.5 py-px text-[11px]' : ''"
    :title="info.nome"
  >
    <i class="inline-block size-2 shrink-0 rounded-sm" :class="info.cor" />
    {{ curto ? info.curto : info.nome }}
  </span>
</template>
