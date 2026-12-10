<script setup lang="ts">
// Produtos 2 (23/11/2026, Marco): a tela do DaVinci ERP aparece pelo components/ErpTelas.vue, no layout,
// para ficar carregada entre um clique e outro no menu. Esta página só guarda o endereço e o acesso.
// M-258: sem o 'admin' — o middleware erp deixa entrar o completo (só administrador liberado) e quem
// tem só a aba Movimentação (erp_movimentacao, das suas tags).
definePageMeta({ middleware: ['erp'] })

// Ajuda da tela (M-145, 28/11/2026): o mesmo "?" e o mesmo painel da Tabela de Preços. A moldura
// (ErpTelas) diz em que tela o ERP embutido está (useTelaErpProdutos). Na lista (ou quando não deu
// para ler a tela): AJUDA_LISTA. Produto aberto (M-146, em qualquer aba do cadastro): AJUDA_CADASTRO
// ("Ajuda · Cadastro do produto"); com o painel aberto, só troca o texto (useAjuda). Aba Anúncios:
// sem "?" por enquanto (o dono aprovou).
// M-200 (30/11/2026): a Condição virou a 1ª coluna da lista, logo depois da Descrição (sem o selo
// Avulso/Salvado ao lado do nome): "Como ler a lista" ganha o item dela, logo depois da Descrição.
// M-255 (02/12/2026): o item Layout ganha, no fim, a frase da caixinha "Tabela de estoque" (o quadro de
// estoque da direita sempre na tela, ou só ao clicar no estoque).
// M-294 (02/12/2026): o item Layout diz que a coluna Prioridade também começa desmarcada.
// M-363 (03/12/2026): a coluna Tag de envio saiu da lista; o item Estoque fala das tags lado a lado e do Total.
// M-371 (03/12/2026): o item Layout ganha, no fim, a frase das tags e do filtro do Estoque; o Excel segue esse filtro.
// M-463 (04/12/2026): a Tag de envio do produto sem tag no código, no filtro Tags e no item Envio do cadastro.
// Regra sem tag de armazém (10/12/2026): sai a Tag do Configuração. M-742 (10/12/2026): o Incluir tem só o Novo produto.
// M-529 (06/12/2026, revisão): o MEGA da sub-aba Produtos da tela Vendas (que saiu) mora no fim do menu
// Configuração (selo, Vincular com a prévia e o "Criar pastas no MEGA…", Recontar) e o filtro Mídias virou a
// caixa "Sem pasta" do Filtrar de Fotos: os itens Configuração e Fotos e Embalagem ganham uma frase no fim.
const AJUDA_LISTA = {
  titulo: 'Estoque',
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
        { termo: 'Condição', texto: 'fica logo depois da Descrição: Novo ou Salvado.' },
        { termo: 'Custo', texto: 'custo do produto; "—" quer dizer sem custo.' },
        { termo: 'Estoque', texto: 'o disponível de cada tag de envio (no kit, quantos dá para montar); Total soma as tags; clique no número para ver os lançamentos no quadro ao lado (no kit, as peças dele).' },
        { termo: 'Fotos e Embalagem', texto: 'colunas que se ligam no Layout; o selo ("3 fotos", "2 arquivos") abre a janela de arquivos e "—" quer dizer sem arquivo. No Filtrar do Layout, Fotos tem "Com fotos", "Sem fotos" e "Sem pasta" (sem pasta de fotos no MEGA).' },
      ],
    },
    {
      titulo: 'Barra de botões',
      itens: [
        { termo: 'Buscar', texto: 'procura por código (SKU), nome ou EAN.' },
        { termo: 'Estoque, Tags e Situação', texto: 'filtram a lista e podem ser usados juntos. A categoria do produto se filtra no Layout, no "Filtrar" da coluna Produto categoria. Tags é a tag de envio: o fim do código ou, sem tag no código, a Tag de envio do cadastro.' },
        { termo: 'Layout', texto: 'escolhe as colunas (fica lembrado neste navegador) e, em "Filtrar", filtra por coluna. Certificado, Composição, Dimensões, DUIMP, Formato, Garantia e Prioridade começam desmarcadas. Tabela de estoque deixa o quadro da direita sempre na tela; desligada, ele aparece ao clicar no estoque e some no segundo clique. Em Estoque, cada tag de envio mostra o saldo; o Filtrar vale para o Total (Geral) ou para uma tag. Arraste a linha da coluna para mudar a ordem; Ordem original volta como era.' },
        { termo: 'Excel', texto: 'baixa a lista em Excel, uma linha por número, como na tela. Leva só os ativos, ou o que estiver marcado em Situação; o que baixar é escolhido no próprio menu (não segue a busca nem os filtros da tela, só o do Estoque). No produto composto, o Custo é a soma das peças.' },
        { termo: 'Atualizar', texto: 'lê de novo os produtos, o estoque e as colunas que vêm do DaVinci.' },
        { termo: 'Configuração', texto: 'altera de uma vez, nos produtos marcados, Categoria ou Preço. O Preço daqui é um preço interno do cadastro: não muda os anúncios nem a tela Vendas. No fim do menu fica Fotos no MEGA: o selo da conta MEGA (desconectado, clique para conectar), "Vincular pastas pelo nome…" (mostra a prévia antes de ligar; na prévia, "Criar pastas no MEGA…") e "Recontar fotos e embalagens".' },
        { termo: 'Incluir', texto: 'Novo produto: o cadastro em branco de um produto novo, com os campos obrigatórios. Os kits do celular são criados sozinhos. Só administrador.' },
        { termo: 'Selecionar todos', texto: 'marca os produtos da página (até 100); a seleção continua ao trocar de página.' },
        { termo: 'Lixeira', texto: 'manda os marcados para Excluídos, com confirmação. Produto com estoque ou que faz parte de kit ativo ou inativo nunca é excluído.' },
      ],
    },
    {
      titulo: 'Passo a passo',
      numerada: true,
      itens: [
        'Busque o produto pelo código ou pelo nome.',
        'Se precisar, filtre por Estoque, Tags ou Situação; a categoria do produto, no Layout (Produto categoria › Filtrar).',
        'Em Layout, marque as colunas que quer ver. Arraste a linha da coluna para mudar a ordem; Ordem original volta como era.',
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
// M-146 (28/11/2026): o cadastro do produto aberto (data-product-editor="true"). Conferido com o ERP
// (product-details.js): EAN, Modelo, Certificado, Número e Validade só leitura (M-71); a Categoria de
// venda é a da linha, com as opções do departamento dela (M-73). Quando chegarem o Modelo digitável /
// Certificado por menu e a Categoria de venda pela tabela de contas, estas frases mudam.
// M-186/M-187 (30/11/2026): o EAN digitável (como o Modelo da M-142, que estava desatualizado aqui) e a
// Garantia (meses) só leitura depois de Validade: o item "EAN, Modelo, Certificado, Número e Validade"
// virou 5 itens, na ordem da tela; o parêntese dos campos cinza e a Observação das tags, com os textos
// exatos do pedido.
// M-201 (30/11/2026): a Condição do cadastro tem um valor só (escolha única, como a Cor).
// M-211 (01/12/2026): na ordem da tela, Composição e Produto modelo antes da Cor (a 1ª linha é Nome |
// Composição | Produto modelo | Cor | …) e o "Modelo" vira "Modelo do certificado", depois do
// Certificado (o CERTIFICADO é EAN | Certificado | Modelo do certificado | Número | Validade | Garantia).
// M-276 (02/12/2026): o NCM digitado entre Condição de venda e DUIMP padrão, e na Observação das tags.
// M-533 (06/12/2026): a aba Fiscal — o item novo Origem fiscal e, depois dele, NCM e DUIMP padrão (o texto de antes).
const AJUDA_CADASTRO = {
  titulo: 'Cadastro do produto',
  conteudo: [
    {
      titulo: 'Para que serve',
      itens: [
        'Mostra tudo do produto em uma tela: identificação, certificado, dimensões, venda e arquivos.',
        'Os campos de fundo cinza são travados nesta tela (Nome, Código, Situação, Custo, as medidas "Real", Número e Validade).',
      ],
    },
    {
      titulo: 'Como ler os campos',
      itens: [
        { termo: 'Asterisco (*)', texto: 'campo obrigatório. É só um aviso: nada é recusado.' },
        { termo: 'Composição', texto: 'grava na hora; uma só, das cadastradas para o centro de custo do produto (Cadastros › Estoque composição). No kit, vem sozinha quando o código bate com a estrutura.' },
        { termo: 'Produto modelo', texto: 'grava na hora; um só, dos cadastrados para o centro de custo do produto (Cadastros › Estoque modelo).' },
        // M-251 (02/12/2026): o campo novo, logo depois do Produto modelo (a ordem da tela). M-514
        // (06/12/2026): mostra só o gravado; saiu a frase do cinza (o modelo da Importação no lugar).
        { termo: 'Produto modelo fabricante', texto: 'o administrador digita; grava ao sair do campo e vale em todas as tags.' },
        { termo: 'Cor', texto: 'grava na hora, ao escolher no menu.' },
        // M-529 (06/12/2026): saiu "Em branco, vale o da linha da tela Vendas." — com a carga do EAN
        // gravada (scripts/produto_ean_carga_m529.py), o EAN da linha deixa de ser a reserva.
        { termo: 'EAN', texto: 'o administrador digita; grava ao sair do campo e vale em todas as tags.' },
        { termo: 'Certificado', texto: 'escolha no menu uma das certificações de Compras › Certificações.' },
        { termo: 'Modelo do certificado', texto: 'vem do certificado; sem certificado fica vazio.' },
        { termo: 'Número e Validade', texto: 'só leitura; vêm do certificado.' },
        // M-529 (fechamento): a sub-aba Produtos de Vendas saiu e, desde a M-525, a Garantia é digitada aqui, no
        // produto (de 0 a 120; 0 = sem garantia), como o NCM; saiu "Muda em Vendas › Produtos." e ela não é mais
        // campo cinza.
        { termo: 'Garantia (meses)', texto: 'o administrador digita, de 0 a 120 (0 = sem garantia); grava ao sair do campo e vale em todas as tags.' },
        { termo: 'Dimensões', texto: '"Real" é a medida do produto; "Anúncio" é a medida para usar nos anúncios: fica guardada aqui e grava ao sair do campo.' },
        { termo: 'Centro de custo e Categoria', texto: 'gravam na hora, ao escolher no menu.' },
        { termo: 'Categoria de venda', texto: 'é a da linha da tela Vendas: pede confirmação, porque muda o preço da linha inteira. Fica travada em produto sem linha ou quando o Centro de custo é de outro departamento.' },
        // M-366 (03/12/2026): a aba Envio, com uma linha por tag, no lugar do item Tag de envio; M-369: o resumo com o mouse.
        { termo: 'Envio', texto: 'o estoque de cada tag; Total soma todas. O que se salva vale para todas as tags. Passe o mouse na tag para ver o resumo e lançar Entrada, Saída ou Transferir. No produto sem tag no código (ex.: z0218), a Tag de envio, em cima da tabela, diz em qual tag o estoque dele conta; só o administrador muda, e o código continua igual.' },
        // M-294 (02/12/2026): a Prioridade, logo depois (a ordem da tela).
        { termo: 'Prioridade', texto: 'o sistema envia primeiro a tag escolhida, se tiver estoque, e troca o produto nos pedidos Em aberto. Só em produto simples com o mesmo número em outra tag; vale para o número inteiro.' },
        // M-372 (03/12/2026): a janela das regras.
        { termo: 'Regras de prioridade', texto: 'a geral dá a ordem das tags; a específica vale mais, nos dias e horários marcados, pela hora em que o pedido entrou. Sai pela primeira tag com estoque.' },
        { termo: 'Condição', texto: 'grava na hora; uma só: Novo ou Salvado (as de Cadastros › Estoque condições).' },
        { termo: 'Condição de venda', texto: 'regra especial de margem do produto; abre uma janela própria.' },
        // M-533 (06/12/2026): a aba Fiscal, a última da ficha (depois da Estrutura): Origem fiscal, NCM e DUIMP padrão,
        // na ordem da tela. NCM e DUIMP padrão com o texto de antes.
        { termo: 'Origem fiscal', texto: 'o administrador escolhe no menu uma das de Cadastros › Origem fiscal (0 a 8); grava na hora e vale em todas as tags.' },
        // M-276 (02/12/2026): o NCM digitado (desde a M-533, na aba Fiscal, depois da Origem fiscal).
        { termo: 'NCM', texto: 'o administrador digita os 8 números; grava ao sair do campo e vale em todas as tags. Em branco, mostra em cinza o do cadastro fiscal (só informa). A nota só usa este NCM nos faturadores liberados para isso.' },
        { termo: 'DUIMP padrão', texto: 'grava ao sair do campo.' },
      ],
    },
    {
      titulo: 'Arquivos',
      itens: [
        { termo: 'Fotos e Embalagem', texto: 'ficam na pasta da linha da tela Vendas. Os produtos da mesma linha usam a mesma pasta, e duas linhas também podem dividir uma pasta: o que for enviado aparece em todos.' },
        { termo: 'Fotos medidas e Fotos salvado', texto: 'são do produto: valem para o mesmo código em qualquer tag.' },
        { termo: '+ Adicionar', texto: 'abre a janela para enviar os arquivos.' },
      ],
    },
    {
      titulo: 'Passo a passo',
      numerada: true,
      itens: [
        'Confira os campos com asterisco (*): os de fundo branco se preenchem aqui; os de fundo cinza são travados nesta tela.',
        'Preencha as medidas de Anúncio.',
        'Escolha Cor, Categoria e Condição.',
        'Envie as fotos, a embalagem e as fotos das medidas.',
        'Clique em Fechar para salvar e voltar à lista.',
      ],
    },
    {
      titulo: 'Observação',
      itens: [
        'Só mude a Categoria de venda se quiser mudar o preço da linha inteira.',
        'Cor, EAN, Garantia, Centro de custo, Condição, NCM, DUIMP padrão e as medidas de Anúncio valem para o mesmo código em qualquer tag (ex.: dg115.ci e dg115.sp).',
        'Fechar volta para a lista com a busca, os filtros e a página em que você estava.',
        'Com a Ajuda aberta, o botão Fechar fica atrás deste painel; clique no "?" para fechar a Ajuda.',
        'Nos kits, a aba Estrutura mostra os componentes.',
        'Esta tela é só para administradores.',
      ],
    },
  ],
}
// M-256 (02/12/2026): a aba Movimentação (data-products-tab="movimentacao") tem a ajuda dela. M-389
// (03/12/2026): os itens da linha por produto, na ordem da tela.
const AJUDA_MOVIMENTACAO = {
  titulo: 'Movimentação',
  conteudo: [
    {
      titulo: 'Como ler a lista',
      itens: [
        { termo: 'Estoque', texto: 'o disponível de cada tag de envio; Total soma as tags. Clique no número para ver só aquela tag; clique no Total para voltar.' },
        { termo: 'Entrada e Saída', texto: 'clique para ver quem lançou e os pedidos; na linha com várias tags, clique antes na tag.' },
        { termo: 'Saldo e Reserva', texto: 'os de agora' },
        { termo: 'Pedidos enviados', texto: 'pedidos das saídas do período.' },
        { termo: 'Pedidos conferidos', texto: 'só conta o pedido se o Conferido do código foi marcado no mesmo dia da saída.' },
        { termo: 'Conferido', texto: 'na linha com várias tags, clique na tag para conferir; o traço diz que só parte foi conferida.' },
        { termo: 'Layout', texto: 'o Filtrar escolhe o que aparece na lista. Em Estoque, cada tag de envio mostra o saldo; o Filtrar de Estoque escolhe as tags e as contas passam a ser só delas. Arraste a linha da coluna para mudar a ordem; Ordem original volta como era.' },
      ],
    },
  ],
}
// 05/12/2026: a aba Produtos só para consultar (erp_produtos, a permissão estoque_produtos).
const AJUDA_CONSULTA = {
  titulo: 'Estoque',
  conteudo: [
    {
      titulo: 'Como ler a lista',
      itens: [
        'Mostra os produtos e kits das suas tags de estoque. Aqui só se consulta: nada é alterado.',
        { termo: 'Estoque', texto: 'o disponível de cada tag de envio (no kit, quantos dá para montar); Total soma as tags.' },
        { termo: 'Fotos', texto: 'o selo ("3 fotos") abre as fotos do produto; "—" quer dizer sem arquivo.' },
        { termo: 'Estoque, Tags e Categoria', texto: 'filtram a lista e podem ser usados juntos.' },
      ],
    },
  ],
}
const telaProdutos = useTelaErpProdutos()
// M-258: quem tem só a aba Movimentação (sem `erp`) vê sempre a ajuda dela, mesmo antes de a tela dizer onde está.
const auth = useAuthStore()
useAjuda(() => (auth.user?.erp !== true ? (auth.user?.erp_produtos === true && telaProdutos.value !== 'movimentacao' ? AJUDA_CONSULTA : AJUDA_MOVIMENTACAO) : telaProdutos.value === 'lista' ? AJUDA_LISTA : telaProdutos.value === 'cadastro' ? AJUDA_CADASTRO : telaProdutos.value === 'movimentacao' ? AJUDA_MOVIMENTACAO : null))
</script>

<template>
  <div />
</template>
