<script setup lang="ts">
// App Uranyx › Smart Cooking › editor da receita nossa: a porção (uma só, como
// nas 227 do fornecedor) e a nutrição. Números inteiros (o fornecedor só manda
// int; "4,5" volta como erro da API do app); as unidades da nutrição são fixas
// (kcal, g, g, g).
import {
  idCampoMaquina, LIMITES_RECEITA_LOCAL, problemasDoCampo, UNIDADES_PORCAO_SUGERIDAS,
  type ProblemaReceitaMaquina, type ReceitaLocalEntrada,
} from '~/lib/appUranyx'

const props = withDefaults(defineProps<{
  receita: ReceitaLocalEntrada
  porCampo?: Record<string, ProblemaReceitaMaquina[]>
}>(), { porCampo: () => ({}) })

const msgs = (campo: string) => problemasDoCampo(props.porCampo, `porcao.${campo}`)

const NUTRICAO: { campo: 'calorias' | 'proteinas' | 'carboidratos' | 'gorduras'; rotulo: string; unidade: string; max: number }[] = [
  { campo: 'calorias', rotulo: 'Calorias', unidade: 'kcal', max: 5000 },
  { campo: 'proteinas', rotulo: 'Proteínas', unidade: 'g', max: 1000 },
  { campo: 'carboidratos', rotulo: 'Carboidratos', unidade: 'g', max: 1000 },
  { campo: 'gorduras', rotulo: 'Gorduras', unidade: 'g', max: 1000 },
]

const campo = 'h-9 w-full rounded-md border bg-background px-2 text-sm'
</script>

<template>
  <section :id="idCampoMaquina('porcao')" class="space-y-4 rounded-xl border bg-card p-4" aria-label="Porção e nutrição">
    <h2 class="text-sm font-semibold">Porção e nutrição</h2>
    <div class="grid gap-3 sm:grid-cols-4">
      <label :id="idCampoMaquina('porcao.quantidade')" class="space-y-1 text-sm">
        <span class="text-muted-foreground">Rende</span>
        <input v-model.number="receita.porcao.quantidade" type="number" min="1" max="10000" step="1" :class="campo" />
        <AppUranyxMaquinaProblemas compacto :lista="msgs('quantidade')" />
      </label>
      <label :id="idCampoMaquina('porcao.unidade')" class="space-y-1 text-sm">
        <span class="text-muted-foreground">Unidade</span>
        <input v-model="receita.porcao.unidade" list="unidades-porcao-maquina" :maxlength="LIMITES_RECEITA_LOCAL.unidade_porcao" :class="campo" />
        <datalist id="unidades-porcao-maquina">
          <option v-for="u in UNIDADES_PORCAO_SUGERIDAS" :key="u" :value="u" />
        </datalist>
        <AppUranyxMaquinaProblemas compacto :lista="msgs('unidade')" />
      </label>
      <label :id="idCampoMaquina('porcao.preparo_min')" class="space-y-1 text-sm">
        <span class="text-muted-foreground">Preparo (min)</span>
        <input v-model.number="receita.porcao.preparo_min" type="number" min="0" max="1440" step="1" :class="campo" />
        <AppUranyxMaquinaProblemas compacto :lista="msgs('preparo_min')" />
      </label>
      <label :id="idCampoMaquina('porcao.cozimento_min')" class="space-y-1 text-sm">
        <span class="text-muted-foreground">Cozimento (min)</span>
        <input v-model.number="receita.porcao.cozimento_min" type="number" min="0" max="1440" step="1" :class="campo" />
        <AppUranyxMaquinaProblemas compacto :lista="msgs('cozimento_min')" />
      </label>
    </div>
    <label :id="idCampoMaquina('porcao.instrucao')" class="block space-y-1 text-sm">
      <span class="text-muted-foreground">Instrução da porção (quase sempre vazia: só 1 das 227 usa)</span>
      <input v-model="receita.porcao.instrucao" :maxlength="LIMITES_RECEITA_LOCAL.instrucao" :class="campo" />
      <AppUranyxMaquinaProblemas compacto :lista="msgs('instrucao')" />
    </label>
    <div class="space-y-1">
      <span class="text-sm text-muted-foreground">Nutrição (por receita)</span>
      <div class="grid gap-3 sm:grid-cols-4">
        <label v-for="n in NUTRICAO" :id="idCampoMaquina(`porcao.${n.campo}`)" :key="n.campo" class="space-y-1 text-sm">
          <span class="text-xs text-muted-foreground">{{ n.rotulo }}</span>
          <span class="flex items-center gap-1.5">
            <input v-model.number="receita.porcao[n.campo]" type="number" min="0" :max="n.max" step="1" :class="campo" />
            <span class="w-8 text-xs text-muted-foreground">{{ n.unidade }}</span>
          </span>
          <AppUranyxMaquinaProblemas compacto :lista="msgs(n.campo)" />
        </label>
      </div>
    </div>
  </section>
</template>
