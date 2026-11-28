<script setup lang="ts">
// Produtos 2 (23/11/2026, Marco): a tela do DaVinci ERP aparece pelo components/ErpTelas.vue, no layout,
// para ficar carregada entre um clique e outro no menu. Esta página só guarda o endereço e o acesso.
definePageMeta({ middleware: ['admin', 'erp'] })

// Ajuda da tela (M-145, 28/11/2026): o mesmo "?" e o mesmo painel da Tabela de Preços. A moldura
// (ErpTelas) diz em que tela o ERP embutido está (useTelaErpProdutos). Na lista (ou quando não deu
// para ler a tela): o texto abaixo. Produto aberto: sem "?" até chegar o texto do pedido "Ajuda ·
// Cadastro do produto". Aba Anúncios: sem "?" por enquanto (o dono aprovou).
const AJUDA_LISTA = {
  titulo: 'Produtos 2',
  conteudo: [
    {
      titulo: 'Para que serve',
      itens: [
        'Mostra todos os produtos e kits, com custo e estoque, e abre o cadastro de cada um.',
        'Aqui se consulta o cadastro e se completa o que fica no DaVinci (cor, condição, fotos).',
      ],
    },
    {
      titulo: 'Como ler a lista',
      itens: [
        { termo: 'Descrição', texto: 'nome do produto; clique para abrir o cadastro.' },
        { termo: 'Custo', texto: 'custo do produto; "—" quer dizer sem custo.' },
        { termo: 'Estoque', texto: 'o que está disponível (no kit, quantos kits dá para montar); clique no número para ver os lançamentos no quadro ao lado (no kit, as peças dele).' },
        { termo: 'Abaixo do mínimo', texto: 'aviso embaixo do nome: o estoque está menor que o estoque mínimo do produto.' },
        { termo: 'Fotos e Embalagem', texto: 'colunas que se ligam no Layout; o selo ("3 fotos", "2 arquivos") abre a janela de arquivos e "—" quer dizer sem arquivo.' },
      ],
    },
    {
      titulo: 'Barra de botões',
      itens: [
        { termo: 'Buscar', texto: 'procura por código (SKU), nome ou EAN.' },
        { termo: 'Estoque, Tags, Categoria e Situação', texto: 'filtram a lista e podem ser usados juntos. Tags é a tag de envio (o fim do código).' },
        { termo: 'Layout', texto: 'escolhe as colunas (fica lembrado neste navegador) e, em "Filtrar", filtra por coluna.' },
        { termo: 'Excel', texto: 'baixa a lista em Excel; o que baixar é escolhido no próprio menu (não segue a busca nem os filtros da tela).' },
        { termo: 'Atualizar', texto: 'lê de novo os produtos, o estoque e as colunas que vêm do DaVinci.' },
        { termo: 'Configuração', texto: 'altera de uma vez, nos produtos marcados, Categoria, Preço ou Tag. O Preço daqui é um preço interno do cadastro: não muda os anúncios nem a Tabela de Preços. Trocar a Tag muda o código do produto.' },
        { termo: 'Selecionar todos', texto: 'marca os produtos da página (até 100); a seleção continua ao trocar de página.' },
        { termo: 'Lixeira', texto: 'manda os marcados para Excluídos, com confirmação. Hoje a exclusão é recusada com um aviso. Produto com estoque ou que faz parte de kit nunca é excluído.' },
      ],
    },
    {
      titulo: 'Passo a passo',
      numerada: true,
      itens: [
        'Busque o produto pelo código ou pelo nome.',
        'Se precisar, filtre por Estoque, Tags, Categoria ou Situação.',
        'Em Layout, marque as colunas que quer ver.',
        'Clique no nome para abrir o cadastro.',
        'Clique no número do estoque para ver os lançamentos.',
      ],
    },
    {
      titulo: 'Observação',
      itens: [
        'Mudar um filtro volta para a primeira página e desmarca os produtos selecionados.',
        'Os filtros voltam ao normal quando a página é recarregada.',
        'A lista mostra 100 produtos por página (Anterior e Próxima).',
      ],
    },
  ],
}
const telaProdutos = useTelaErpProdutos()
useAjuda(() => (telaProdutos.value === 'lista' ? AJUDA_LISTA : null))
</script>

<template>
  <div />
</template>
