<script setup lang="ts">
// M-990 (Prévia 157, 16/12/2026) — Compras: a conta do Simulador, linha a linha em US$ e R$, como o
// servidor devolve (POST /api/importacao/simulador/calcular, M-987: as linhas na ordem da conta, a do
// FATOR não vem nelas). Comum ao quadro "Teste" da aba Simulador e à janela "Simular fator"; quem usa
// escreve o fator embaixo. Linha `destaque` (TOTAL DO PROCESSO, VALOR POR UNIDADE / KIT) em negrito;
// a alíquota da linha, quando vem, em cinza ao lado do nome (18,00%).
import { textoDecimal, textoPct, type Calculo } from '~/lib/importacaoCotacao'

defineProps<{
  calculo: Calculo | null
  carregando?: boolean
  erro?: string | null
  /** O que aparece sem conta (falta o valor ou a quantidade). */
  vazio?: string
}>()
const valor = (v: unknown) => textoDecimal(v) || '—'
</script>

<template>
  <div data-simulador-conta>
    <div v-if="erro" class="conta-erro" role="alert" data-erro-conta>{{ erro }}</div>
    <div v-else-if="!calculo" class="conta-cinza" data-conta-vazia>{{ carregando ? 'Calculando…' : (vazio || '—') }}</div>
    <table v-else class="conta-tabela" :class="{ 'conta-velha': carregando }" data-tabela-conta>
      <thead>
        <tr>
          <th class="text-left"></th>
          <th>US$</th>
          <th>R$</th>
        </tr>
      </thead>
      <tbody>
        <tr
          v-for="(l, i) in calculo.linhas"
          :key="i"
          :class="{ 'conta-destaque': l.destaque }"
          :data-linha-conta="l.label"
        >
          <td class="text-left">
            {{ l.label }}<span v-if="l.aliquota != null" class="conta-aliquota" data-aliquota> {{ textoPct(l.aliquota) }}</span>
          </td>
          <td data-usd>{{ valor(l.usd) }}</td>
          <td data-brl>{{ valor(l.brl) }}</td>
        </tr>
      </tbody>
    </table>
  </div>
</template>

<style scoped>
.conta-tabela {
  width: 100%;
  border-collapse: collapse;
  font-variant-numeric: tabular-nums;
}
.conta-tabela th {
  height: 26px;
  padding: 0 8px;
  font-size: 11px;
  font-weight: 700;
  text-align: right;
  white-space: nowrap;
  color: hsl(var(--muted-foreground));
  border-bottom: 1px solid hsl(var(--border));
}
.conta-tabela td {
  height: 26px;
  padding: 0 8px;
  font-size: 12px;
  text-align: right;
  white-space: nowrap;
  border-bottom: 1px solid rgb(229, 231, 235);
}
.conta-tabela th.text-left,
.conta-tabela td.text-left {
  text-align: left;
  white-space: normal;
}
.conta-destaque td {
  font-weight: 700;
}
.conta-aliquota {
  /* O espaço antes da alíquota ("II 18,00%"): o do template some na compilação (condense). */
  margin-left: 0.35em;
  font-weight: 400;
  color: hsl(var(--muted-foreground));
}
/* Recalculando: a conta de antes fica, mais clara, até a nova chegar (sem piscar). */
.conta-velha {
  opacity: 0.55;
}
.conta-cinza {
  font-size: 12px;
  color: hsl(var(--muted-foreground));
}
.conta-erro {
  font-size: 12px;
  color: hsl(var(--destructive));
}
</style>
