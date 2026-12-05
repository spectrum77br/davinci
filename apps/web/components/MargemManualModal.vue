<script setup lang="ts">
// Manual prático da aba Margem (Eduardo, 02/09: "manual pratico de como
// funciona margem... so uma explicação para nao esquecermos"). Janela
// estática — só texto, nada de chamada à API. Mantenha em dia quando as
// regras mudarem (mínimas, robô, alertas).
import { X } from 'lucide-vue-next'

defineProps<{ open: boolean }>()
const emit = defineEmits<{ (e: 'close'): void }>()
</script>

<template>
  <div
    v-if="open"
    class="fixed inset-0 bg-black/60 flex items-center justify-center z-50 p-4"
    @click.self="emit('close')"
  >
    <div class="bg-background border rounded-lg w-full max-w-2xl p-5 space-y-4 max-h-[90vh] overflow-y-auto">
      <div class="flex items-start">
        <div>
          <h2 class="text-lg font-semibold">Manual da Margem</h2>
          <p class="text-xs text-muted-foreground">Como esta aba funciona — pra não esquecermos.</p>
        </div>
        <Button class="ml-auto" size="sm" variant="ghost" @click="emit('close')">
          <X class="size-4" />
        </Button>
      </div>

      <div class="space-y-4 text-sm leading-relaxed">
        <section class="space-y-1">
          <h3 class="font-semibold">O que a aba faz</h3>
          <p class="text-muted-foreground">
            Mostra a margem real de cada pedido dos últimos 30 dias, cruzando o Bling com o
            repasse do marketplace. A aba <span class="font-medium text-foreground">Pendentes</span> lista só o que precisa
            de um olho humano; a aba <span class="font-medium text-foreground">Buscar pedido</span> acha qualquer pedido,
            inclusive os já aprovados ou reprovados.
          </p>
        </section>

        <section class="space-y-1">
          <h3 class="font-semibold">Por que um pedido fica Pendente</h3>
          <ul class="list-disc pl-5 space-y-1 text-muted-foreground">
            <li><span class="font-medium text-foreground">Margem baixa</span> — a margem ficou abaixo da mínima, ou o item está sem mínima (sem categoria de venda, sem conta ou conta sem Margem mínima).</li>
            <li><span class="font-medium text-foreground">Saldo divergente</span> — o saldo do Bling e o da plataforma não batem (o Efetivo aparece R$ 0,00 até conciliar).</li>
            <li><span class="font-medium text-foreground">Aguardando saldo da plataforma</span> — ML, Shopee e TikTok só contam com o repasse REAL; enquanto ele não chega, o Efetivo fica em branco e o pedido espera.</li>
            <li><span class="font-medium text-foreground">Frete divergente</span> — o frete cobrado fugiu da regra da conta.</li>
          </ul>
        </section>

        <section class="space-y-1">
          <h3 class="font-semibold">De onde vem a margem mínima</h3>
          <ul class="list-disc pl-5 space-y-1 text-muted-foreground">
            <!-- M-497 e M-506 (05/12/2026): a mínima vem da conta da Tabela de Preços; sem ela, o pedido não é liberado e diz o porquê. A mínima antiga (produto, Queima de estoque, 9%) não decide mais. -->
            <li>Da <span class="font-medium text-foreground">Margem mínima da conta</span> em Tabela de Preços › Contas, pela categoria de venda do produto (25,00 = 25%; 0,00 = 0%).</li>
            <li>Categoria de venda com <span class="font-medium text-foreground">"Obedece a margem mínima"</span> desmarcada → mínima 0%: aprova até 0%.</li>
            <li>Produto <span class="font-medium text-foreground">sem categoria de venda</span>, loja <span class="font-medium text-foreground">sem conta ligada</span> para a categoria ou conta <span class="font-medium text-foreground">sem Margem mínima</span> → o pedido não é liberado com margem nenhuma: fica Pendente, a coluna Margem Mín. fica em branco e o motivo aparece ao parar o mouse nela, no recado das Observações e no Threema.</li>
            <li><span class="font-medium text-foreground">Condição de venda</span> do produto (tela Estoque, período pela data do pedido) ativa e margem dentro do piso dela → margem baixa não trava o pedido (aparece o selo na coluna Margem Mín.). Produto sem condição no dia do pedido não tem exceção.</li>
          </ul>
        </section>

        <section class="space-y-1">
          <h3 class="font-semibold">O que o robô faz sozinho (a cada 30 min)</h3>
          <ul class="list-disc pl-5 space-y-1 text-muted-foreground">
            <li>Pedido pendente por <span class="font-medium text-foreground">margem baixa ou problema de saldo</span> → move no Bling pra <span class="font-medium text-foreground">Aguardando Cancelamento</span> e escreve o recado nas Observações da venda ("segurado para análise"). O pedido <span class="font-medium text-foreground">fica na aba Pendentes</span> até alguém decidir.</li>
            <!-- 02/12/2026 (dono: "precisamos remover essas regra de reprovar automaticamente"): o robô não reprova mais sozinho — segura e pergunta. -->
            <li>O robô <span class="font-medium text-foreground">não reprova sozinho</span>: na margem abaixo da mínima o aviso do Threema pergunta <span class="font-medium text-foreground">"aprovar?"</span>, com o link de aprovar pelo celular. Para reprovar, use a aba Margem. O link vale 7 dias e só age enquanto o pedido continua segurado sem decisão — se alguém já decidiu, a página só avisa quem.</li>
            <li>De hora em hora o robô revê os segurados por margem baixa: se o repasse da plataforma melhorou e a margem passou (mínima ou Condição de venda), ele mesmo aprova e avisa.</li>
            <li>Margem <span class="font-medium text-foreground">acima de 60%</span> → só manda um alerta no Threema (geralmente é custo errado no cadastro do produto), quando o alerta está ligado. Não mexe no pedido e avisa uma única vez.</li>
            <li>O robô <span class="font-medium text-foreground">não segura</span>: divergência de <span class="font-medium text-foreground">frete</span> e o "aguardando saldo" de <span class="font-medium text-foreground">ML, Shopee e TikTok</span> — esses só esperam o repasse; quando ele chega, o pedido aprova sozinho ou vira pendente de margem. O item sem mínima é segurado mesmo esperando o repasse.</li>
          </ul>
        </section>

        <section class="space-y-1">
          <h3 class="font-semibold">Aprovar e Reprovar</h3>
          <ul class="list-disc pl-5 space-y-1 text-muted-foreground">
            <li><span class="font-medium text-foreground">Aprovar</span> um pedido segurado (ou um reprovado antigo do robô) devolve a venda ao fluxo normal no Bling — sai de Aguardando Cancelamento.</li>
            <li><span class="font-medium text-foreground">Reprovar</span> um pedido segurado confirma o cancelamento: ele continua em Aguardando Cancelamento no Bling.</li>
            <li>O <span class="font-medium text-foreground">link do Threema</span> (aprovar) faz exatamente a mesma coisa que o botão Aprovar aqui na aba.</li>
            <li><span class="font-medium text-foreground">Reprovado</span> some da lista de pendentes; pra achar depois, use a aba Buscar pedido.</li>
          </ul>
        </section>

        <section class="space-y-1">
          <h3 class="font-semibold">Botões do topo</h3>
          <ul class="list-disc pl-5 space-y-1 text-muted-foreground">
            <li><span class="font-medium text-foreground">Informar</span> — mostra quem recebe no Threema os avisos automáticos do robô (pedido segurado com a pergunta se aprova, reavaliação e margem alta). O envio é sempre do robô. Quem recebe e o liga/desliga do alerta de margem alta são escolhidos só por admin, em Cadastros › Threema.</li>
            <li><span class="font-medium text-foreground">planilha</span> (admins) — baixa a rentabilidade por pedido no período escolhido.</li>
            <li><span class="font-medium text-foreground">atualizar</span> — força a atualização agora. A aba já se atualiza sozinha a cada 1 minuto.</li>
            <li><span class="font-medium text-foreground">Excel</span> — baixa todas as linhas dos filtros escolhidos (não só a página da tela), com as mesmas colunas da tabela.</li>
          </ul>
          <p class="text-muted-foreground">O filtro <span class="font-medium text-foreground">situações do Bling</span> separa pela coluna Situação (ex.: Aguardando Cancelamento, Cancelado); só aparecem as que existem nos outros filtros.</p>
        </section>
      </div>
    </div>
  </div>
</template>
