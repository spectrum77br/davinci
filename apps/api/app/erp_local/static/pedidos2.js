'use strict';
// M-176/M-177 (Pedidos 2, 29/11/2026): a lista das vendas das contas refeita no padrão do Produtos 2.
// Saíram a faixa do modo, o "…" e a frase do título, o "Todas as lojas", o Atualizar do canto, o painel
// da direita, as abas, o "Pesquisar" e o seletor Situação, a linha "Imprimir etiquetas selecionadas" e o
// botão Rastreio da linha (a janela da venda continua com os dela). No lugar, a barra do Produtos 2:
// Buscar | Plataforma | Contas | Equipes | Situação | Data | Layout | Excel | Atualizar e, à direita,
// "N pedidos · N selecionados". As mesmas classes de listings-tab.js / product-list.js (catalog-bar…,
// p2-grid, p2-layout…, lst-menu, lst-pager), com atributos próprios (data-pv-…) para os cliques de lá
// não agirem aqui nem os daqui lá. Nenhum texto daqui diz "loja" nem cita o Bling.
// A lista vem pronta do ERP: POST /api/erp-local/store-sales/lista (filtros, ordem e páginas de 50 no
// servidor). Centro de custo e Produtos condições moram no DaVinci (POST /api/produto-regras/lista, o
// mesmo corpo do Produtos 2) e Chamado também (POST /api/chamados/por-pedidos): a tela monta as listas
// de SKUs e de números dos filtros e manda ao ERP. Só leitura: nada daqui grava no ERP.
// 11/12/2026: a Data filtra pelo dia da compra (de fábrica) ou pelo DIA DO ENVIO (o do Controle de Estoque,
// que mora no DaVinci): o menu Data escolhe (pvDataPor) e o período vira os pedidos enviados nele (pvEnvioResolver).
// 08/12/2026: a hora da etiqueta, a da impressão, o horário de corte da plataforma e os vídeos do pedido vêm
// do que o Controle de Estoque e a Devolução guardam (POST /api/pedidos-venda/expedicao, uma vez por página).
// E a etiqueta imprime daqui pelas rotas do Controle de Estoque (a 1ª impressão é carimbada lá, no DaVinci).
// Pedidos próprios: no modo consulta e dentro do DaVinci a tela é só esta lista (vazia até a troca); no
// ERP aberto sozinho fora do modo consulta (banco local, homologação) as abas continuam, para os testes
// da operação própria.
// M-693 (Prévia 130, Parte A, aprovada pelo dono em 09/12/2026: "Troque o nome da tabela de pedidos de venda
// para pedidos. Tire a observação embaixo de pedidos de venda. Crie subaba pedidos e manutenção."): o título é
// "Pedidos" (app.js, chrome.js), sai a frase de baixo dele e, no lugar dela, as subabas Manutenção | Pedidos
// (pvSubabas, abaixo). A subaba Pedidos é esta lista, sem mudança; a Manutenção ganha a lista dela na M-694.
const PV_PAGE=50,PV_QUERY_MAX=300,PV_SKU_MAX=150;
const pvOwnTab=()=>!state?.consulta?.active&&!document.body.classList.contains('embedded');
// ─── Pedidos de consulta (09/12/2026, Marco: os grupos de Cadastros › Usuários grupos) ───────────────────────────
// "O pessoal de estoque será do grupo de estoque (...) ao invés de controle de estoque (...) pedidos também poderá
// ver, na aba de usuários escolhendo as tabelas que poderão ser vistas por ele; então ele não terá essa ideia de
// Layout: poderá ver o que for permitido para o grupo dele." Quem não é administrador e tem a permissão erp_pedidos
// abre ESTA lista só para consultar (nivel.js: nível "movimentacao" com erpPessoa.pedidos). O que muda:
//   - a lista vem do DaVinci (POST /api/pedidos-consulta/lista, o mesmo corpo e a mesma resposta da do ERP), já
//     dentro da cerca da pessoa (as tags de estoque e as lojas da equipe dela), nunca de /api/erp-local;
//   - as colunas são as de PV_CONSULTA (as do registro apps/api/app/services/acesso_colunas.py, tabela "pedidos")
//     menos as que os grupos dela fecham (erpColunasDoGrupo); o grupo pode tirar o Layout (valem as abertas, na
//     ordem de fábrica). 16/12/2026: entraram a Localização, o Monitorar e a Nota e, depois, a Categoria de venda, as
//     Produtos condições e o Centro de custo (os valores vêm prontos com a lista, `regras`: pvRuleOf); 17/12/2026: com
//     o Filtrar delas, sobre o catálogo dos pedidos da cerca (GET /api/pedidos-consulta/produtos: pvCatalogoEnsure);
//   - nada de painel do pedido, ficha da venda, Excel, etiqueta lida na conta nem "Ler na conta": número, cliente
//     e situação são só texto. A etiqueta guardada no sistema imprime como no Controle de Estoque (o botão e as
//     marcadas), para quem tem o Controle de Estoque "ver" (as rotas são as de lá);
//   - sem o estado do ERP: o Atualizar e a releitura de cada minuto pedem só a lista.
// 10/12/2026 (Eduardo: o pessoal do Controle de Estoque passa a trabalhar aqui, "travada em layout"): entram o Status
// na plataforma e o Envio (a leitura da Logística, POST /api/pedidos-venda/logistica) e o Chamado (POST
// /api/pedidos-venda/chamados), só texto, sem painel. Para o operador de estoque o servidor manda a tabela travada
// (acesso_colunas.COLUNAS_DO_ESTOQUE, sem Layout), a não ser que o Layout dele esteja liberado (11/12/2026: a caixinha
// "A pessoa usa o Layout nesta tabela" do grupo que lhe abre Pedidos; sem Pedidos, a chave por pessoa —
// erp_acesso.layout_liberado): aí vem o Layout, com as colunas de trabalho só para começar (`padrao`). O Imprimir
// some no pedido cuja etiqueta a pessoa não imprime (`restrita`: algum item de outro armazém ou equipe), como no
// Controle de Estoque.
const PV_CONSULTA_ROTA='/api/pedidos-consulta/lista';
const PV_CONSULTA=new Set(['data','cliente','total','reembolso','situacao','status','localizacao','logistica','nota','envio','previsao_entrega','plataforma','conta','corte','produtos','sku','qtd','produtos_categoria','categoria_venda','produtos_condicoes','centro_custo','tag_envio','cep','imprimir','etiqueta','impressao','chamado','video_envio','video_devolucao','devolucao']);
// O "Filtrar" do Layout que não depende do cadastro do ERP (Produtos e Código buscam nele). M-817 (12/12/2026): a Etiqueta
// saiu do Layout e virou o filtro Etiqueta da barra.
// 16/12/2026 (Eduardo: o Filtrar do Monitorar também para quem só consulta): os grupos vêm do DaVinci já na cerca da
// pessoa e sem as opções que o grupo dela desliga (pedido_logistica._para_a_consulta).
// 17/12/2026 (Eduardo: "isso tem que se basear na configuração de grupo", "se marcar que e para ver e para ver", "não
// pode ter uma trava"): e o Total e a Previsão de entrega, que só pedem a resposta da lista (o valor digitado e
// `contagens.previsao`). O servidor filtra dentro da cerca da pessoa e tira o filtro (e a contagem) da coluna que o grupo
// dela fecha (services/pedidos_consulta.FILTROS_DAS_COLUNAS).
// 17/12/2026 (a mesma regra): e o Status na plataforma (M-913). A tela não lê os casos da Logística (são todos os
// pedidos): manda só os textos desmarcados (`fora`) e o servidor do DaVinci põe os casos (pedidos_consulta.lista); o ERP
// conta e filtra dentro da cerca da pessoa. As opções são as da contagem da lista (`contagens.status`).
// 17/12/2026 (Eduardo: "isso tem que se basear na configuração de grupo / porque eu marquei todos e mesmo assim nao
// apareceu", "se marcar que e para ver e para ver", "não pode ter uma trava"): e o do Vídeo envio, do Vídeo devolução,
// da Devolução, do Reembolso e do Chamado. A tela manda só a escolha; os números da lista inteira são do servidor
// (services/pedidos_consulta.filtros_da_lista_inteira), que os manda ao ERP sem eles chegarem aqui (pvTodosNoCorpo e
// pvBody). E o da Descrição, do Código, da Categoria de venda, das Produtos condições e do Centro de custo: a busca e as
// opções saem do catálogo dos produtos que aparecem nos pedidos da cerca da pessoa (pvCatalogoEnsure), com os mesmos
// valores da tela inteira; um código de fora da cerca daria zero pedidos, então o filtro dá o mesmo.
// Com as duas frentes juntas, quem só consulta tem o Filtrar de TODA coluna filtrável (PV_FILTERABLE) que o grupo dele
// deixa aberta (pvFiltra). Na ordem de fábrica do Layout.
const PV_CONSULTA_FILTRA=new Set(['plataforma','total','produtos','sku','produtos_categoria','categoria_venda','produtos_condicoes','centro_custo','status','previsao_entrega','logistica','tag_envio','video_envio','video_devolucao','devolucao','reembolso','chamado']);
// M-959 (16/12/2026): quem tem só a subaba Devolução (a linha Devoluções dos grupos, sem o Pedidos) também está na
// consulta, e vê só ela: nem a lista nem outra subaba (pvSemPedidos). M-1015 (17/12/2026): o mesmo para quem tem só a
// subaba Manutenção (a linha Manutenção dos grupos): vê só ela e abre nela; com as duas, as duas (abre na Manutenção).
const pvConsulta=()=>erpNivel==='movimentacao'&&(erpPessoa?.pedidos===true||erpPessoa?.devolucao===true||erpPessoa?.manutencao===true);
const pvSemPedidos=()=>pvConsulta()&&erpPessoa?.pedidos!==true;
// 11/12/2026 (Marco: "só admin e as equipes podem alterar, fazer essas coisas que botamos tudo em Produtos ... as 3
// de vendas"): quem só consulta e é de uma das três equipes de venda (o /me: erp_pedido_produtos) abre o painel do
// pedido que já tem número no sistema, só com a venda, os produtos (Alterar, Incluir e Tirar) e as alterações, lido
// do DaVinci na cerca dela (GET /api/pedidos-consulta/resumo). Para os outros o número continua só texto.
const pvConsultaAltera=s=>erpPessoa?.pedidoProdutos===true&&!!s?.bling_number&&!(s.source||s.copia);
const pvDoGrupo=()=>erpColunasDoGrupo('pedidos');
const pvSemLayout=()=>pvConsulta()&&pvDoGrupo().semLayout;
const pvImprime=()=>!pvConsulta()||erpPessoa?.imprime===true;
// 10/12/2026 (migração do Controle de Estoque): as colunas que eram de lá (Imprimir, Status na plataforma, Envio e
// Chamado) só para quem tem o Controle de Estoque "ver" (o pessoal do estoque; o servidor:
// deps.erp.require_pedidos_do_estoque). Quem tem só o erp_pedidos dos grupos segue como em 09/12. 14/12/2026: o Envio
// também para quem tem a linha Envios Melhor Envio dos grupos (a etiqueta se faz no painel que abre nele).
// 16/12/2026: a Localização é a mesma leitura do Status (POST /api/pedidos-venda/logistica), com a mesma regra.
// 17/12/2026 (Eduardo: "isso tem que se basear na configuração de grupo / porque eu marquei todos e mesmo assim nao
// apareceu", "se marcar que e para ver e para ver", "não pode ter uma trava"): Status na plataforma, Localização, Envio
// e Chamado saíram daqui. Quem decide é só a caixinha do grupo (pvDoGrupo().ocultas), como no servidor (POST
// /api/pedidos-venda/logistica e /chamados, deps.erp.require_pedidos_ler). Fica só o Imprimir (a ação de imprimir).
const PV_DO_ESTOQUE=new Set(['imprimir']);
// 14/12/2026 (Marco: "a parte de reembolso tem que ser incluída pra eles também"): a coluna Reembolso (a soma e a
// janela "Reembolsos do pedido") também na consulta, só para quem tem a subaba Reembolsos (erpPessoa.reembolsos).
const pvColunaAberta=key=>!pvConsulta()||PV_CONSULTA.has(key)&&!pvDoGrupo().ocultas.has(key)&&(!PV_DO_ESTOQUE.has(key)||pvImprime())&&(key!=='reembolso'||erpPessoa?.reembolsos===true)&&(key!=='nota'||erpPessoa?.notas===true);
// 02/12/2026: o Pedidos ganhou duas vistas, "Todos os pedidos" (a lista) e "Pedidos Flex" (flex-pedidos.js).
// 03/12/2026 (pedido do dono: "tiraremos pedidos flex dali"): a aba SAIU da tela. O que importa do Flex abre
// no painel do Envio (pedidos2-paineis.js) e no filtro Situação (pvFlexOpcoes). A vista continua no código,
// sem entrada na tela (pvTrocarVista só é chamada pelos testes), guardada para quando o Flex sair da
// Logística do DaVinci e as ferramentas dela (Atualizar em lote, Excel, "sem peça") precisarem de lugar.
let pvVista='todos';
const pvNaTela=()=>page==='orders'&&salesView==='store'&&!storeSaleDetail;
function pvNoFlex(){return pvNaTela()&&pvVista==='flex'&&typeof flexAcesso!=='undefined'&&flexAcesso.ok&&typeof flexPedidosPage==='function';}
// ─── Subabas Gerente | Devolução | Logística | Manutenção | Pedidos | Reembolsos (M-693, 10/12/2026; M-792, 11/12/2026) ──
// A fileira fica no lugar da frase de baixo do título, antes da barra, em todas as subabas e também no modo
// consulta. Sem símbolo e sem contagem. A escolhida vai no passo da navegação (navigation.js, como salesView): o
// Voltar do navegador volta à subaba de antes.
// M-792 (11/12/2026, regra do dono: "em toda tela com Gerente, o Gerente é a 1ª aba e é ela que abre ao entrar; as
// demais em ordem alfabética; quem não vê o Gerente abre na 1ª aba que pode ver"): a ordem é FIXA, Gerente |
// Logística | Manutenção | Pedidos | Reembolsos, cada aba só para quem tem a permissão dela (pvSubabasDaPessoa). A
// Logística é a M-794 (pedidos2-logistica.js): sem o arquivo, ela não aparece. M-868 (14/12/2026): a Devolução
// (pedidos2-devolucoes.js) entra logo depois do Gerente e NUNCA é a de entrada (quem não vê o Gerente continua abrindo
// na Logística ou na Manutenção, como antes dela), a não ser para quem só tem ela (M-959). Entrar pela porta da tela abre na
// subaba de ENTRADA (pvSubabaDeEntrada: o Gerente, se a pessoa o vê; senão, a 1ª que ela vê): a 1ª abertura e o F5
// (pvSubaba nasce null = ainda não decidida; decide no 1º desenho, com a pessoa já conhecida), o menu Vendas › Gestão
// e o da esquerda do ERP (pvSubabaDoMenu: chrome.js, app.js) e o menu do DaVinci, que guarda a tela carregada e avisa
// quando a pessoa entra de novo (components/ErpTelas.vue, 'erp-entrou-pedidos'). Abrem DIRETO na Pedidos
// (pvSubabaPedidos): o "V 310306" do estoque e o erp-abrir-pedido (product-stock.js, openSaleByNumber) e o ?subaba=
// (pvAbrirSubaba). O sino do Gerente (gerente.js) e o ?subaba=reembolsos continuam abrindo as deles.
// pvOnList (a lista à vista) vale só na Pedidos: o que chega da lista ou do DaVinci com outra subaba aberta não
// redesenha a tela, e os cliques da lista não agem lá.
const PV_SUBABAS=[['gerente','Gerente'],['devolucao','Devolução'],['logistica','Logística'],['manutencao','Manutenção'],['pedidos','Pedidos'],['reembolsos','Reembolsos']];
let pvSubaba=null;
// 10/12/2026: na consulta, a Manutenção (custo e valor) só para quem tem o Pedidos dos grupos (nivel.js erpPessoaDe).
// M-1015 (17/12/2026): pela linha Manutenção dos grupos (erp_manutencao), com ou sem o Pedidos.
const pvComManutencao=()=>!pvConsulta()||erpPessoa?.manutencao===true;
// M-748 (11/12/2026, Prévia 142, Parte C): "Reembolsos", para quem abre o Pedidos inteiro (pedidos2-reembolsos.js) e,
// desde 11/12/2026 (Marco: "ativa pedidos pra eles ver o reembolso"), para as equipes de venda no Pedidos de consulta
// (nivel.js erpPessoaDe: o Pedidos dos grupos com a permissão `reembolso`; sem a conta e sem a lixeira). O DaVinci
// diz o mesmo (routers/pedido_reembolsos.py).
const pvComReembolsos=()=>(!pvConsulta()||erpPessoa?.reembolsos===true)&&typeof prPagina==='function';
// 15/12/2026 (Eduardo: "essa página de reembolso é só para aparecer para admin, o pessoal na verdade faz pelo pedidos
// mesmo"): a SUBABA é só de quem abre o Pedidos inteiro. As equipes continuam com a coluna Reembolso e a janela
// "Reembolsos do pedido" (pvComReembolsos), onde está o formulário inteiro.
const pvSubabaReembolsos=()=>!pvConsulta()&&pvComReembolsos();
// O "+ Reembolso" da barra da lista: a entrada certa das equipes. A coluna Reembolso vem desmarcada para quem também tem
// o Controle de Estoque (as colunas de trabalho), e sem a subaba não sobraria onde incluir.
const pvReembolsoNaBarra=()=>!pvSubabaReembolsos()&&pvComReembolsos()&&erpPessoa?.reembolsosEdita===true;
// M-794: a Logística (as regras de status, pedidos2-logistica.js): no Pedidos inteiro, sempre; na consulta, quem tem
// a Logística "ver" (nivel.js erpPessoaDe: `logistica`). Sem o arquivo, nunca.
const pvComLogistica=()=>(!pvConsulta()||erpPessoa?.logistica===true&&!pvSemPedidos())&&typeof plPagina==='function';
// M-868: a Devolução (as peças devolvidas e o Financeiro por pedido, pedidos2-devolucoes.js): no Pedidos
// inteiro, sempre; na consulta, quem tem a linha Devoluções dos grupos (M-959, 16/12/2026; nivel.js erpPessoaDe).
const pvComDevolucao=()=>(!pvConsulta()||erpPessoa?.devolucao===true)&&typeof pdoPagina==='function';
const pvOnList=()=>pvNaTela()&&!pvNoFlex()&&pvSubaba==='pedidos';
// M-724 (10/12/2026, Prévia 136): "Gerente", para quem vê a tela Pedidos (gerente.js: gerenteVisivel). Embaixo, só as
// Tarefas e o Resumo da Pedidos (a página /gerente?area=pedidos do DaVinci num quadro, gerente.js): sem a barra e
// sem a lista.
const pvGerenteVisivel=()=>typeof gerenteVisivel==='function'&&gerenteVisivel('pedidos');
// A fileira é montada ABA POR ABA, cada uma com a sua regra (coordenadora, 10/12, com a migração do estoque para a
// tela Pedidos): a Gerente, pvGerenteVisivel (o pessoal do estoque não vê até o Eduardo decidir; o servidor diz o
// mesmo, services/gerentes.ve_os_pedidos); a Devolução, pvComDevolucao; a Logística, pvComLogistica; a Manutenção, pvComManutencao (na consulta,
// só quem tem a linha Manutenção dos grupos, M-1015); a Pedidos, sempre (menos para quem tem só a Devolução e/ou só a Manutenção,
// sem o Pedidos dos grupos); a Reembolsos, pvSubabaReembolsos. Com uma aba só (o pessoal do estoque: só a Pedidos; quem
// tem só a Manutenção: só ela), nem a fileira.
const PV_SUBABA_DA_PESSOA={gerente:()=>pvGerenteVisivel(),devolucao:()=>pvComDevolucao(),logistica:()=>pvComLogistica(),manutencao:()=>pvComManutencao(),pedidos:()=>!pvSemPedidos(),reembolsos:()=>pvSubabaReembolsos()};
const pvSubabasDaPessoa=()=>PV_SUBABAS.filter(([id])=>PV_SUBABA_DA_PESSOA[id]());
const pvTemSubaba=id=>pvSubabasDaPessoa().some(([s])=>s===id);
// M-792: a subaba de entrada: o Gerente, se a pessoa o vê; senão, a 1ª que ela vê, na ordem da fileira, pulando a
// Devolução (M-868: a entrada não mudou com ela). M-959: quem só tem a Devolução entra nela. M-1015: quem tem a Manutenção
// sem o Pedidos entra na Manutenção (a 1ª da fileira depois da Devolução).
const pvSubabaDeEntrada=()=>pvSubabasDaPessoa().find(([id])=>id!=='devolucao')?.[0]||(pvSemPedidos()?'devolucao':'pedidos');
function pvSubabas(){
 const abas=pvSubabasDaPessoa();
 if(abas.length<2)return '';
 return `<div id="pv-subabas" class="pv-subabas" role="tablist" aria-label="Pedidos">${abas.map(([id,nome])=>`<button type="button" role="tab" data-pv-subaba="${id}" aria-selected="${pvSubaba===id}" class="${pvSubaba===id?'active':''}">${nome}</button>`).join('')}</div>`;
}
// A subaba ainda não decidida (a 1ª abertura, o F5) ou a guardada que a pessoa não tem (o Voltar do navegador, um
// passo antigo) vira a de entrada. Com o nível ainda lendo (nivel.js), espera: o Gerente depende dele.
function pvSubabaDaPessoa(){
 if(typeof erpNivel!=='undefined'&&erpNivel===null)return;
 // 14/12/2026: a subaba Envios Melhor Envio saiu (a etiqueta se faz no painel do Envio, pedidos2-melhor-envio.js): quem
 // ainda a tinha guardada cai na Pedidos.
 if(pvSubaba==='melhorenvio')pvSubaba='pedidos';
 if(!pvSubaba||!pvTemSubaba(pvSubaba))pvSubaba=pvSubabaDeEntrada();
}
// M-724: a subaba Gerente: as subabas e, embaixo, o lugar do quadro (gerente.js); nada da barra nem da lista.
function pvGerentePage(consulta){
 return `<section class="native-list pv-list pv-gerente${consulta?' pv-consulta':''}" data-pv-gerente>${!consulta&&pvOwnTab()?salesTabs():''}${pvSubabas()}${typeof gerentePage==='function'?gerentePage('pedidos'):''}</section>`;
}
// Põe a subaba (quem chama desenha depois): fecha o que estava aberto na que sai (menu da barra, painel do lado) e a
// lista da que entra é lida de novo.
function pvIrParaSubaba(nova){
 pvSubaba=nova;pvMenu='';if(typeof pvPainelFechar==='function')pvPainelFechar();
 if(nova==='manutencao'&&typeof pmEntrar==='function')pmEntrar(); // M-694: a lista é lida de novo ao entrar
 if(nova==='reembolsos'&&typeof prEntrar==='function')prEntrar(); // M-748: idem
 if(nova==='logistica'&&typeof plEntrar==='function')plEntrar(); // M-794: idem
 if(nova==='devolucao'&&typeof pdoEntrar==='function')pdoEntrar(); // M-868: idem
}
// Troca de subaba (o clique na fileira): uma que a pessoa não tem não faz nada.
function pvTrocarSubaba(nova){
 if(!pvTemSubaba(nova)||nova===pvSubaba||!pvNaTela())return;
 pvIrParaSubaba(nova);
 pvRender();
}
// M-792: entrar pela porta da tela: a subaba de entrada (quem chama desenha depois).
function pvSubabaDoMenu(){const nova=pvSubabaDeEntrada();if(pvSubaba===nova)return;pvIrParaSubaba(nova);}
// M-792: abrir direto na Pedidos (o "V 310306" do estoque, o erp-abrir-pedido e o ?subaba=; quem chama desenha depois).
function pvSubabaPedidos(){if(pvSubaba==='pedidos')return;pvIrParaSubaba('pedidos');}
// M-694 + M-703 (10/12/2026): a subaba Manutenção é a lista dos lançamentos Manutenção da Devolução, com
// Código, Custo, Técnico, Serviço e Valor, a barra, o Layout e o Excel dela (pedidos2-manutencao.js, que troca
// o aviso da M-693). O Finalizar é a M-695. No modo consulta ela é só consulta.
function pvManutencaoPage(){return pmPagina();}
const pvPresencial=s=>s?.channel==='presencial';
const pvNumeroDaVenda=s=>pvPresencial(s)?s.bling_number:s.number;
// M-1045 (17/12/2026, Prévia 185): o pedido para a pessoa é o nº NA PLATAFORMA; sem ele (balcão), o nº que a
// venda já tem, sem "Bling". As chaves (pvNumeroDaVenda, pvNumeroDe, pvSaleKey, pvPicks, rotas, data-*) não mudam.
const pvNumeroVisivel=s=>String(s?.number||s?.bling_number||'').trim();
// texto puro (aviso, aria): o nome da plataforma + o nº ("Shopee 2612162AWPSD54"); balcão ou sem nº da plataforma: só o nº
const pvPedidoTexto=s=>{const n=pvNumeroVisivel(s);if(!n||pvPresencial(s)||!s.number)return n;const nome=pvPlataformaNome(s);return nome?`${nome} ${n}`:n;};
// título: símbolo (pvPlataformaMarca) + nº; sem nº da plataforma: sem símbolo
const pvPedidoHtml=s=>{const n=pvNumeroVisivel(s);if(!n)return pvDash;const m=s.number&&!pvPresencial(s)?pvPlataformaMarca(s):'';return `<span class="pv-pedido-marca">${m}<span class="pv-pedido-num">${esc(n)}</span></span>`;};
const pvSaleKey=s=>`${s.channel}|${s.store_id}|${pvNumeroDaVenda(s)}`;
const pvNorm=t=>String(t??'').normalize('NFD').replace(/[\u0300-\u036f]/g,'').toLocaleLowerCase('pt-BR');
const pvAZ=(a,b)=>String(a).localeCompare(String(b),'pt-BR');
const pvDash='—';
const pvMoney=v=>v===null||v===undefined||v===''||!Number.isFinite(Number(v))?pvDash:brl(v).replace(/^R\$\s*/,'');
// O dia da venda em Brasília (dd/mm/aaaa), como o servidor o manda (`data`): o mesmo do filtro Data e
// do Excel. O created_at vem em UTC (a venda das 22:30 daqui já é o dia seguinte lá): não se corta ele.
const pvDay=s=>s?.data||pvDash;
const pvTip=t=>t?` title="${esc(t)}"`:'';
// Recusa do ERP: o "modo consulta" sem o texto do modo (que cita quem manda hoje).
function pvReplyText(d,fallback){
 if(d?.code==='consulta')return 'Desligado no modo consulta.';
 return d?.message||(typeof d?.detail==='string'?d.detail:d?.detail?.message)||fallback;
}

// ─── Colunas (M-176 item 5, M-177 itens 1–2) ─────────────────────────────────────────────────────
// Caixinha e Pedido marketplace sempre (fixos ao rolar para o lado; 30/11/2026: o pedido é o da conta, é
// ele que abre o painel). As outras com a largura do pedido (a mesma do .pv-col-<chave> do bling-layout.css).
// As chaves são as do Excel (contrato §7.2).
// M-786 (11/12/2026, prévia aprovada pelo dono com fotos): as colunas em GRUPOS, na ordem do menu Layout e da
// tabela (o grupo é o 5º campo de cada coluna). M-911 (15/12/2026, Prévia 163, parte D de 6, aprovada pelo dono): são
// 6; o último é Problemas, com Reembolso e Chamado, e a coluna Estoque saiu da tela (Quantidade continua). O
// "estoque" salvo no Layout de alguém é ignorado, como qualquer chave que não existe mais.
// A ordem dos grupos é fixa; dentro do grupo a pessoa arruma (PV_ORDEM, abaixo). Na M-786 saíram a coluna Número
// (o número do sistema antigo, que não é mais usado: o dado segue no pedido e a busca por ele não muda) e a Rastreamento (com o selo "Ler na conta" e o filtro "Com código / Sem
// código"; o código de rastreio continua guardado). A coluna Logística passou a se chamar Monitorar.
const PV_GRUPOS=[['pedido','Pedido'],['estoque','Estoque'],['logistica','Logística'],['envio','Envio'],['devolucao','Devolução'],['problemas','Problemas']].map(([id,nome])=>({id,nome}));
const pvColumns=[
 // ── Pedido
 ['data','Data',88,'','pedido'],['cliente','Cliente',210,'','pedido'],['cep','CEP',90,'','pedido'],
 // M-785 (11/12/2026, Prévia 143 aprovada pelo dono com fotos): a Plataforma (só o símbolo, com o nome na dica)
 // separada da Conta (só o nome da conta), logo antes dela. No Excel vai o nome escrito.
 ['plataforma','Plataforma',84,'','pedido'],['conta','Conta',170,'','pedido'],
 ['situacao','Situação',196,'','pedido'],['total','Total (R$)',96,'','pedido'],
 // ── Estoque
 // Qtd (08/12/2026, Marco, ao lado do QTD do Controle de Estoque: "a qtd também poderia ser um desses"): a
 // quantidade de cada item, linha a linha com Descrição e Código; o cabeçalho ordena pela soma da venda.
 // "Quantidade" por extenso no Layout e no Excel; "Qtd" só no cabeçalho da lista (Marco, 08/12/2026).
 ['produtos','Descrição',300,'','estoque'],['sku','Código',170,'','estoque'],['qtd','Quantidade',64,'Qtd','estoque'],
 ['produtos_categoria','Produtos categoria',130,'','estoque'],['categoria_venda','Categoria de venda',150,'','estoque'],
 ['produtos_condicoes','Produtos condições',130,'','estoque'],['centro_custo','Centro de custo',130,'','estoque'],
 // ── Logística
 // 01/12/2026: o status do pedido NA PLATAFORMA, o mesmo da coluna "Status Plataforma" da Logística (lido
 // de lá para os pedidos da página). O clique abre o painel "Status do pedido N", com o envio e a
 // localização. Só na tela: o Excel não leva esta coluna (PV_SO_NA_TELA).
 ['status','Status na plataforma',150,'Status','logistica'],
 // 09/12/2026 (Marco: "a localização do status tem que ser um campo do Layout, se desvincular do Status,
 // como na Logística"): onde o envio está, que só se via abrindo o painel "Status do pedido N". É a mesma
 // leitura do Status (o que a Logística guarda do pedido); a linha saiu do painel e virou esta coluna, que
 // a pessoa marca ou não no Layout. Começa desmarcada e é só da tela, como Status, Envio e Monitorar.
 ['localizacao','Localização',220,'','logistica'],
 // 01/12/2026: o dia que a loja promete ao comprador (Shopee e Amazon no pedido, Mercado Livre no envio);
 // onde a loja não diz (TikTok, cópias), "—". No cabeçalho vai abreviada (96px: com ela as colunas de
 // sempre ainda cabem na lista ao lado do painel, sem rolar); no Layout e no Excel, o nome inteiro.
 ['previsao_entrega','Previsão de entrega',96,'Prev. entrega','logistica'],
 // 03/12/2026 (pedido do dono: "a parte de logística toda vai para dentro de Layout, com a mesma regra que
 // já é hoje, a pessoa escolhe se quer que apareça a coluna ou não"): o filtro "Logística" saiu da barra e
 // virou esta coluna, com o "Filtrar" dela no Layout. M-786: chama-se "Monitorar" e a célula diz só "Atenção"
 // quando o pedido está em algum grupo da Logística (em vermelho se algum é grave), com os grupos e as
 // explicações na dica. Começa desmarcada. Só na tela, como Status e Envio (o Excel não a leva). A chave segue
 // 'logistica': o Layout salvo e o "Filtrar" abrem iguais.
 ['logistica','Monitorar',96,'','logistica'],
 // ── Envio
 // 02/12/2026 (pedido do dono: "terá uma nova coluna envio e nela estará se é flex ou se é agência ou
 // envio próprio ou correios, para todos esses tipos de pedidos"): como o pedido sai. Vem com o Status
 // (a mesma leitura do DaVinci): o que a plataforma disse e, onde ela não diz, a Impressão cadastrada
 // na conta (em cinza, e a dica diz que veio do cadastro). Só na tela, como o Status.
 ['envio','Envio',104,'','envio'],
 // 08/12/2026 (pedido do Marco: "na aba de pedidos faremos igual essa parte no controle de estoque:
 // adicionaremos as colunas de etiqueta, impressão, o horário de corte da plataforma que está ali em conta, e
 // também coluna de vídeo envio e vídeo devolução"): o que o Controle de Estoque e a Devolução guardam do
 // pedido, lido do DaVinci para os pedidos da página (pvExpEnsure). Começam desmarcadas e são só da tela.
 // Corte: o "envio dd/mm hh:mm" que lá fica embaixo da Conta (o "despachar até" da plataforma). M-817 (12/12/2026): o
 // nome é "Corte" também no Layout e no cadastro de grupos (era "Horário de corte"); é também o filtro Corte da barra.
 ['corte','Corte',96,'','envio'],
 // Imprimir etiqueta: o botão que abre a etiqueta guardada no sistema, como no Controle de Estoque.
 // Etiqueta: a palavra de sempre (Aguardando, Disponível) e, ao lado, a hora em que ela ficou pronta.
 // Impressão: a hora da 1ª impressão. Vídeo envio: o da embalagem. Vídeo devolução: o da abertura do pacote.
 ['imprimir','Imprimir etiqueta',104,'Imprimir','envio'],['etiqueta','Etiqueta',156,'','envio'],['tag_envio','Tag de envio',130,'','envio'],
 ['video_envio','Vídeo envio',96,'','envio'],['impressao','Impressão',96,'','envio'],
 // M-808 (11/12/2026, Prévia 146, 2 de 3, aprovada pelo dono): "Nota", depois de Impressão: os botões XML e PDF da NF
 // PRODUTO, os mesmos da Notas fiscais / Faturamento NF (pvNfEnsure, abaixo). Sem NF produto, "—"; a NF embalagem
 // não entra (decisão do dono). Começa desmarcada e é só da tela (botões não vão ao Excel). Só no Pedidos inteiro
 // (fora de PV_CONSULTA): a leitura pede a permissão Notas fiscais "ver" no DaVinci.
 ['nota','Nota',112,'','envio'],
 // ── Devolução
 ['video_devolucao','Vídeo devolução',116,'','devolucao'],
 // M-836 (Devolução → Pedidos, parte D de 8, prévia aprovada pelo dono em 13/12/2026): "Devolução", depois do Vídeo
 // devolução: o botão amarelo "Iniciar" no pedido em Aguardando Devolução (para quem pode mudar a situação), a data da
 // devolução salva, ou "—". Ligada por padrão e só da tela (pedidos2-devolucao.js: a célula e a janela).
 ['devolucao','Devolução',104,'','devolucao'],
 // ── Problemas (M-911)
 // M-696 (Prévia 130, Parte D, aprovada pelo dono em 09/12/2026: "Crie uma coluna reembolso em pedidos e vamos
 // colocar esse custo em reembolso"): "Reembolso" é a palavra do dono. Já ligada; vai ao Excel como número. Só
 // mostra (pvReembolsoEnsure, abaixo) e não entra em conta nenhuma (Total, margem, relatórios). Não é o
 // "Reembolso cliente" nem o "Reembolso (R$)" da Prévia 123, que são outras colunas.
 ['reembolso','Reembolso',96,'','problemas'],['chamado','Chamado',104,'','problemas'],
].map(([key,label,width,head,grupo])=>({key,label,width,head:head||label,grupo}));
const PV_PICK_COL=34,PV_NUMBER_COL=214;
const pvDefault=new Set(['data','cliente','total','reembolso','situacao','status','envio','previsao_entrega','plataforma','conta','imprimir','devolucao']);
const PV_SO_NA_TELA=new Set(['status','envio','localizacao','logistica','corte','imprimir','impressao','video_envio','video_devolucao','nota','devolucao']);
// M-469 (04/12/2026): o Layout, a tabela e o Excel na ordem da pessoa (app.js, ordemLista), arrastando a linha no Layout;
// a de fábrica é a de pvColumns. Caixinha e Pedido marketplace ficam parados. A escolha fica neste navegador.
// M-786: a coluna só troca de lugar com outra do MESMO grupo, e a ordem dos grupos é fixa. A ordem guardada (a
// mesma chave de antes) é lida com cada coluna de volta ao grupo dela, na ordem que a pessoa tinha lá dentro
// (`arrumar`). Ao soltar (`soltar`): pela alça do menu vêm só as colunas do grupo arrastado, que entram nos
// lugares delas na lista inteira; pelo cabeçalho da tabela, a coluna entra antes da vizinha da direita do vão, ou
// depois da vizinha da esquerda, a que for do grupo dela (solta entre colunas de outros grupos, nada muda).
const pvGrupoDe=key=>pvColumns.find(c=>c.key===key)?.grupo;
const PV_ORDEM={attr:'data-pv-ordem',colunas:['erp.pedidos2.colunas_ordem',()=>pvColumns],desenhar:()=>pvRender(),
 arrumar:lista=>PV_GRUPOS.flatMap(g=>lista.filter(c=>c.grupo===g.id)),
 soltar(ids,{id,th,antes,depois}){
  const todas=ordemLista(PV_ORDEM).map(c=>c.key),grupo=pvGrupoDe(id);
  if(!th){
   if(!ids.every(k=>pvGrupoDe(k)===grupo))return null;
   const dentro=new Set(ids),fila=[...ids];
   return todas.map(k=>dentro.has(k)?fila.shift():k);
  }
  const sem=todas.filter(k=>k!==id);
  if(depois!==undefined&&pvGrupoDe(depois)===grupo)sem.splice(sem.indexOf(depois),0,id);
  else if(antes!==undefined&&pvGrupoDe(antes)===grupo)sem.splice(sem.indexOf(antes)+1,0,id);
  else return null;
  return sem;
 }};
const pvLayoutColumns=()=>(pvSemLayout()?pvColumns:ordemLista(PV_ORDEM)).filter(c=>pvColunaAberta(c.key));
const PV_COLUMNS_KEY='erp.pedidos2.colunas';
let pvColumnChoice=null;
// À vista = aberta para a pessoa (pvColunaAberta) e marcada no Layout (sem Layout, todas as abertas).
const pvShown=key=>pvColunaAberta(key)&&(pvSemLayout()||pvEscolhida(key));
function pvEscolhida(key){
 if(!pvColumnChoice){pvColumnChoice={};try{const saved=JSON.parse(localStorage.getItem(PV_COLUMNS_KEY)||'{}');if(saved&&typeof saved==='object')for(const c of pvColumns)if(typeof saved[c.key]==='boolean')pvColumnChoice[c.key]=saved[c.key];}catch(_){}}
 return pvColumnChoice[key]??pvPadrao().has(key);
}
// 11/12/2026: o operador de estoque com o Layout liberado começa nas colunas de trabalho (as da trava), não nas de fábrica.
function pvPadrao(){return (pvConsulta()&&pvDoGrupo().padrao)||pvDefault;}
function pvColumnSet(keys,shown){
 pvEscolhida('');for(const key of keys)pvColumnChoice[key]=shown;
 try{localStorage.setItem(PV_COLUMNS_KEY,JSON.stringify(Object.fromEntries(pvColumns.map(c=>[c.key,pvEscolhida(c.key)]))));}catch(_){}
}
const pvVisible=()=>pvLayoutColumns().filter(c=>pvShown(c.key));

// ─── Filtros ─────────────────────────────────────────────────────────────────────────────────────
// Barra (contrato §8): guardam o que está MARCADO; nada marcado (ou tudo) = sem filtro. Situação abre
// em Em aberto (storeSituation, store-sales.js). Layout ("Filtrar", M-177 item 4): guardam o que foi
// DESMARCADO, como no Produtos 2 (tudo marcado = sem filtro; nada marcado = nenhum pedido). Produtos e
// SKU: as caixinhas marcadas (nenhuma = sem filtro). Nada disso fica guardado: zera ao recarregar.
let pvPlataformas=new Set(),pvContas=new Set(),pvEquipes=new Set(),pvDataDe='',pvDataAte='';
// M-257 (02/12/2026): o atalho marcado na Data ('hoje', '7', '30' ou nenhum), só na memória, como De e Até.
let pvDataAtalho='';
// 11/12/2026 (Eduardo, comparando com o Controle de Estoque › Pedidos, que filtra pelo dia em que o pedido saiu): o
// dia que a Data filtra, 'compra' (de fábrica) ou 'envio'. Só na memória, como De e Até: recarregar volta ao dia da
// compra. Sem De nem Até a escolha não filtra nada (nem vai no corpo).
let pvDataPor='compra';
const pvPorEnvio=()=>pvDataPor==='envio'&&!!(pvDataDe||pvDataAte);
// M-817 (12/12/2026, aprovado pelo dono com fotos): o filtro Etiqueta (Aguardando / Disponível) saiu do "Filtrar" do Layout
// e veio para a barra, com a regra da barra (guarda o que foi MARCADO; nada ou tudo marcado = sem filtro). No Layout a
// coluna Etiqueta ficou só com a caixinha de mostrar.
let pvEtiquetas=new Set();
const pvBarNames={plataforma:'Plataforma',conta:'Contas',equipe:'Equipes',situacao:'Situação',envio:'Envio',etiqueta:'Etiqueta'};
const PV_RULE_COLUMNS=['centro_custo','produtos_condicoes','categoria_venda'];
// M-785: e a Plataforma (as mesmas opções do filtro Plataforma da barra; os dois valem juntos, pvPlataformasDoFiltro).
// M-913 (15/12/2026, Prévia 163, parte F de 6, aprovada pelo dono): e os quatro "Sim / Não" (PV_SIM_NAO) e o Status na
// plataforma. O que eles filtram mora no DaVinci: a tela lê os números da lista INTEIRA (pvTodosEnsure e pvUrgEnsure,
// abaixo) e o ERP filtra e conta (`sim_nao` e `status_plataforma` no corpo; `contagens` na resposta).
const PV_SIM_NAO=['video_envio','video_devolucao','devolucao','reembolso'];
const PV_LAYOUT_CHECKS=['plataforma','produtos_categoria','categoria_venda','produtos_condicoes','centro_custo','tag_envio','chamado','previsao_entrega','status',...PV_SIM_NAO];
const PV_LAYOUT_SKUS=['produtos','sku'];
// 03/12/2026: e a Logística, que guarda o que está MARCADO (como fazia na barra: nada marcado = sem filtro).
// M-912: e o Total, que guarda o valor digitado (pvTotal, abaixo).
const PV_FILTERABLE=new Set([...PV_LAYOUT_CHECKS,...PV_LAYOUT_SKUS,'logistica','total']);
let pvOff=Object.fromEntries(PV_LAYOUT_CHECKS.map(k=>[k,new Set()]));
let pvSkuPick={produtos:new Set(),sku:new Set()},pvSkuQuery={produtos:'',sku:''};
// M-912 (15/12/2026, Prévia 163, parte E de 6, aprovada pelo dono): o "Filtrar" do Total (R$) e o da Previsão de entrega.
// Total: "Igual a", "Maior que" ou "Menor que" e um valor só, com vírgula. Ligado = valor que se lê (zero ou mais); o que
// não se lê não filtra e a caixa diz como escrever. `pvTotalPedido` = o filtro da última leitura pedida.
const PV_TOTAL_OPS=[['igual','Igual a'],['maior','Maior que'],['menor','Menor que']];
const PV_TOTAL_NOTA='Digite um valor como 1.000,00.';
let pvTotal={op:'maior',texto:''},pvTotalPedido='null';
// "1.000,00", "1000", "1.000" e "R$ 1.000,5" → "1000.00" (ponto, sem milhar: o corpo da lista); o que não se lê, null.
function pvTotalValor(texto=pvTotal.texto){
 const t=texto.replace(/^\s*R\$/i,'').replace(/\s/g,'').replace(/[.,]$/,'');
 const m=/^(\d{1,3}(?:\.\d{3})+|\d+)(?:,(\d{1,2}))?$/.exec(t)||/^(\d+)\.(\d{1,2})$/.exec(t);
 return m?`${m[1].replace(/\./g,'').replace(/^0+(?=\d)/,'')}.${(m[2]||'').padEnd(2,'0')}`:null;
}
const pvTotalFiltro=()=>{const valor=pvTotalValor();return valor===null?null:{op:pvTotal.op,valor};};
// Mudou o filtro: a lista é pedida de novo. Só o texto ou a bolinha, sem valor que se leia: só o desenho.
function pvTotalMudou(){
 const agora=JSON.stringify(pvTotalFiltro());
 if(agora===pvTotalPedido){pvRender();return;}
 pvTotalPedido=agora;pvChanged();
}
// Previsão de entrega: as caixinhas guardam o desmarcado (pvOff), como as outras do Layout; De e Até, aqui. Valem juntas.
let pvPrevisao={de:'',ate:''};
const PV_PREVISAO=[['vencida','Vencida','Antes de hoje'],['hoje','Hoje',''],['amanha','Amanhã',''],['depois','Depois de amanhã em diante',''],['sem','Sem previsão','']];
// Os marcados da lista (caixinha): valem entre páginas e filtros; o Excel leva só eles.
const pvPicks=new Map();
// O número do pedido no sistema de cada marcado (a impressão das etiquetas é por ele). Fica à parte: o que
// vai ao Excel (`marcados`) segue só com a conta e o número da venda.
const pvPickPedido=new Map();
function pvPick(key,s,on){
 if(on&&s){pvPicks.set(key,{channel:s.channel,store_id:s.store_id,number:pvNumeroDaVenda(s)});pvPickPedido.set(key,pvPresencial(s)?'':String(s.bling_number||''));}
 else{pvPicks.delete(key);pvPickPedido.delete(key);}
}
function pvPicksClear(){pvPicks.clear();pvPickPedido.clear();}
// As opções que existem na lista inteira (a resposta do ERP); ficam até a próxima resposta boa.
let pvOpcoes={plataformas:[],contas:[],equipes:[],situacoes:[],categorias:[],tags:[]};
function pvTakeOpcoes(d){
 // M-773: o cadastro Plataforma que vem com a lista (quem abre só a Pedidos não tem o state do ERP).
 erpPlataformasGuardar(d?.plataformas_cadastro);
 // M-940: e o cadastro Equipe (o Nome de cada número do filtro Equipes), no inteiro e no de consulta.
 erpEquipesGuardar(d?.equipes_cadastro);
 const o=d?.opcoes;if(!o||typeof o!=='object')return;
 const list=(v,old)=>Array.isArray(v)?v:old;
 pvOpcoes={plataformas:list(o.plataformas,pvOpcoes.plataformas),contas:list(o.contas,pvOpcoes.contas),equipes:list(o.equipes,pvOpcoes.equipes).map(String),
  situacoes:list(o.situacoes,pvOpcoes.situacoes),categorias:list(o.categorias,pvOpcoes.categorias).map(String),tags:list(o.tags,pvOpcoes.tags).map(String)};
 pvContasJuntas();
}
// M-970 (16/12/2026, aprovada pelo dono): a coluna Conta, a dica, o filtro Contas e o Excel mostram o nome da conta no
// Cadastros › Contas (`conta`, que o servidor acha); sem conta que case, e na lista de um servidor de antes, o `store`.
const pvContaNome=s=>String(s.conta||s.store||'');
// Duas lojas que dão a mesma conta são UMA opção do filtro (`lojas`), com o valor da primeira. Uma caixinha marcada pela
// outra loja passa a ser a da opção: continua marcada no menu, filtrando (o ERP traz a conta inteira), e o Limpar a tira.
function pvContasJuntas(){
 const opcao=new Map();
 for(const c of pvOpcoes.contas)for(const loja of Array.isArray(c.lojas)?c.lojas:[])opcao.set(`${c.channel}|${loja}`,`${c.channel}|${c.store_id}`);
 if([...pvContas].some(v=>opcao.has(v)&&opcao.get(v)!==v))pvContas=new Set([...pvContas].map(v=>opcao.get(v)??v));
}
// Os nomes das situações: os da resposta (situations) por cima dos do state.
const pvNames=()=>({...((state?.situations||{}).names||{}),...(storeSales?.situations||{})});
function pvSituationList(){
 if(pvOpcoes.situacoes.length)return pvOpcoes.situacoes.map(s=>({id:String(s.id),nome:String(s.nome??s.id)}));
 return Object.entries(pvNames()).map(([id,nome])=>({id:String(id),nome:String(nome)}));
}
// [valor, texto] de cada filtro, em A–Z e "Sem …" por último. Contas: [valor, conta, plataforma].
function pvOptions(key){
 if(key==='plataforma')return pvOpcoes.plataformas.map(p=>[String(p.id),String(p.nome||p.id)]).sort((a,b)=>pvAZ(a[1],b[1]));
 if(key==='conta')return pvOpcoes.contas.map(c=>[`${c.channel}|${c.store_id}`,String(c.nome||c.store_id),String(c.plataforma||nomePlataforma(c.channel))]).sort((a,b)=>pvAZ(a[2],b[2])||pvAZ(a[1],b[1]));
 // M-940: o Nome do cadastro em A–Z; o valor continua o número (é ele que vai ao ERP). Sem nome no cadastro: "—".
 if(key==='equipe')return [...pvOpcoes.equipes.map(e=>[e,equipeDoCadastro(e)||pvDash]).sort((a,b)=>erpEquipeAZ(a[1],b[1])),['sem','Sem equipe']];
 if(key==='situacao'){
  // 11/12/2026: para o armazém o menu são as três que ele lê, sempre e na ordem do trabalho (Em aberto, Em digitação,
  // Em andamento) — também com a lista vazia (sem isso o menu caía em todas as situações do Bling) e sem "Sem
  // situação" (a venda sem pedido no sistema fica fora da cerca dele: nunca traria nada).
  const doArmazem=pvConsulta()?pvDoGrupo().situacoes:null;
  if(doArmazem){const nomes={6:'Em aberto',15:'Em andamento',21:'Em digitação',...pvNames()};return doArmazem.map(id=>[String(id),String(nomes[id]??id)]);}
  // 18/12/2026 (a thatcher sem Em digitação no menu, com "Situação (1)" e a lista vazia): a caixinha marcada que a
  // lista de situações não traz continua no menu, marcada, para poder ser desmarcada.
  const lista=pvSituationList().map(s=>[s.id,s.nome]),tem=new Set(lista.map(([v])=>v)),nomes=pvNames();
  for(const v of pvBarChecked('situacao'))if(v!=='sem'&&!tem.has(v)){tem.add(v);lista.push([v,String(nomes[v]??`Situação ${v}`)]);}
  return [...lista.sort((a,b)=>pvAZ(a[1],b[1])),['sem','Sem situação']];
 }
 if(key==='produtos_categoria')return [...[...pvOpcoes.categorias].sort(pvAZ).map(c=>[c,c]),['sem','Sem categoria']];
 // 11/12/2026, Marco ("esse filtro não devia nem existir e ele não tem em cadastro"): só as tags de Cadastros ›
 // Tag de envio. "Sem tag" saiu: o pedido chega só com o código e a tag é posta aqui (a reserva, o cadastro).
 if(key==='tag_envio')return [...pvOpcoes.tags].sort(pvAZ).map(t=>[t,t]);
 if(key==='categoria_venda')return [...pvRuleValues('categoria_venda').map(v=>[v,v]),['sem','Sem categoria de venda']];
 if(key==='centro_custo')return [...pvRuleValues('centro').map(v=>[v,v]),['sem','Sem centro de custo']];
 if(key==='produtos_condicoes')return [...pvRuleValues('condicoes').map(v=>[v,v]),['sem','Sem condição']];
 if(key==='etiqueta')return [['aguardando','Aguardando'],['disponivel','Disponível']];
 if(key==='chamado')return [['aberto','Aberto'],['resolvido','Encerrado'],['sem','Sem chamado']];
 // M-912: com quantos pedidos há em cada dia (`contagens`, que a lista manda sempre; antes dela, só o nome).
 if(key==='previsao_entrega'){const n=storeSales?.contagens?.previsao;return PV_PREVISAO.map(([v,t,dica])=>[v,n?`${t} (${qty(Number(n[v])||0)})`:t,dica]);}
 // M-913: "Sim" e "Não", e um texto do Status por caixinha, com quantos pedidos há em cada (só com a caixa aberta ou o
 // filtro ligado; antes da contagem, só o nome). Um status desmarcado continua no menu mesmo quando nenhum pedido da
 // lista o tem mais: o filtro segue ligado e a pessoa tem de poder marcar de novo.
 if(PV_SIM_NAO.includes(key)){const n=storeSales?.contagens?.sim_nao?.[key];return [['sim','Sim'],['nao','Não']].map(([v,t])=>[v,n?`${t} (${qty(Number(n[v])||0)})`:t]);}
 if(key==='status'){
  const n=storeSales?.contagens?.status,textos=[...new Set([...Object.keys(n||{}),...pvOff.status])].filter(t=>t!=='sem').sort(pvAZ);
  return [...textos.map(t=>[t,t]),...(n||pvOff.status.has('sem')?[['sem','Sem status']]:[])].map(([v,t])=>[v,n?`${t} (${qty(Number(n[v])||0)})`:t]);
 }
 // Logística: na ordem em que o DaVinci manda (o mais grave primeiro), com quantos pedidos há em cada.
 if(key==='logistica')return pvUrg.grupos.map(g=>[g.chave,`${g.nome} (${qty(g.pedidos)})`,g.dica]);
 // Envio: os modos que o DaVinci manda (Flex só para quem vê o Flex; na consulta, só os pedidos da cerca).
 if(key==='envio')return pvUrg.envio?pvUrg.envio.opcoes.map(o=>[o.chave,o.nome,o.dica]):[];
 return [];
}
function pvBarChecked(key){
 if(key==='plataforma')return pvPlataformas;
 if(key==='conta')return pvContas;
 if(key==='equipe')return pvEquipes;
 if(key==='envio')return pvEnvio;
 if(key==='flex_grupo')return pvFlexGrupos;
 if(key==='etiqueta')return pvEtiquetas;
 const s=storeSituation===null||storeSituation===undefined?[]:Array.isArray(storeSituation)?storeSituation:[storeSituation];
 return new Set(s.map(String));
}
function pvBarSet(key,checked){
 if(key==='plataforma')pvPlataformas=checked;
 else if(key==='conta')pvContas=checked;
 else if(key==='equipe')pvEquipes=checked;
 else if(key==='envio')pvEnvio=checked;
 else if(key==='flex_grupo')pvFlexGrupos=checked;
 else if(key==='etiqueta')pvEtiquetas=checked;
 else storeSituation=checked.size?[...checked].map(v=>v==='sem'?'sem':Number(v)):null;
}
// Ligado = alguma marcada, mas não todas as que existem.
function pvBarOn(key){
 const checked=pvBarChecked(key);if(!checked.size)return false;
 // Envio: todas marcadas ainda é filtro (o servidor decide o que sobra).
 if(key==='envio')return true;
 const options=pvOptions(key);
 return !(options.length&&options.every(([v])=>checked.has(v)));
}
const pvLayoutChecked=key=>pvOptions(key).map(([v])=>v).filter(v=>!pvOff[key].has(v));
// Centro de custo e condições: sem a leitura do DaVinci as opções somem, mas o filtro continua ligado.
// Logística: alguma marcada (todas marcadas ainda é filtro: os pedidos de todos os grupos, não a lista inteira).
// M-912: Total = um valor que se lê; Previsão de entrega = alguma desmarcada, De ou Até.
// M-913: Status = algum desmarcado, com ou sem a contagem (as opções vêm dela).
const pvLayoutOn=key=>key==='logistica'?pvLogistica.size>0:key==='total'?pvTotalValor()!==null:key==='previsao_entrega'?pvOff[key].size>0||!!(pvPrevisao.de||pvPrevisao.ate):key==='status'?pvOff[key].size>0:PV_LAYOUT_SKUS.includes(key)?pvSkuPick[key].size>0:pvOff[key].size>0&&((PV_RULE_COLUMNS.includes(key))&&pvRules.state!=='ok'||pvOptions(key).some(([v])=>pvOff[key].has(v)));
const pvLayoutFiltered=()=>[...PV_FILTERABLE].some(pvLayoutOn);

// ─── Centro de custo e Produtos condições (DaVinci) ──────────────────────────────────────────────
// O mesmo POST /api/produto-regras/lista do Produtos 2 (product-list.js: p2RulesItems, em pedaços de
// P2_RULES_MAX), com todos os produtos do cadastro: as células e os filtros saem daqui. Lido só quando
// a tela precisa (coluna à vista, filtro aberto ou ligado, Excel com a coluna) e de novo quando o state
// muda e a lista de produtos mudou. Sem resposta: células "—" e o filtro avisa.
// Quem só consulta não lê esta rota (nem tem o state): pvBody pede `regras` com a lista e pvRuleOf lê de lá; o Filtrar
// lê o catálogo dela (pvCatalogoEnsure).
let pvRules={from:null,key:null,state:'',produtos:{},lower:null,seq:0,promise:null,catalogo:null,catalogoErro:false};
function pvRulesEnsure({force=false}={}){
 if(pvConsulta())return pvCatalogoEnsure({force});
 if(!state||typeof p2RulesItems!=='function')return Promise.resolve(false);
 if(!force&&pvRules.from===state&&pvRules.promise)return pvRules.promise;
 pvRules.from=state;
 const items=p2RulesItems(),key=JSON.stringify(items);
 if(!force&&key===pvRules.key&&pvRules.state==='ok')return pvRules.promise;
 pvRules.key=key;const seq=++pvRules.seq;pvRules.state='loading';
 const max=typeof P2_RULES_MAX==='number'?P2_RULES_MAX:20000,chunks=[];for(let i=0;i<items.length;i+=max)chunks.push(items.slice(i,i+max));
 pvRules.promise=Promise.all(chunks.map(async produtos=>{
  const r=await fetch('/api/produto-regras/lista',{method:'POST',credentials:'same-origin',headers:{'Content-Type':'application/json',Accept:'application/json'},body:JSON.stringify({produtos})});
  const d=r.ok?await r.json().catch(()=>null):null;if(!d||typeof d.produtos!=='object'||!d.produtos)throw new Error(String(r.status));
  return d.produtos;
 })).then(parts=>{if(seq===pvRules.seq)pvRules={...pvRules,state:'ok',produtos:Object.assign({},...parts),lower:null,values:null};return seq===pvRules.seq;},
  ()=>{if(seq===pvRules.seq)pvRules={...pvRules,state:'erro',produtos:{},lower:null,values:null};return false;})
  .finally(()=>{if(seq===pvRules.seq)pvDepsArrived();});
 return pvRules.promise;
}
// 17/12/2026 (Eduardo: "isso tem que se basear na configuração de grupo / porque eu marquei todos e mesmo assim nao
// apareceu", "se marcar que e para ver e para ver", "não pode ter uma trava"): o catálogo do Filtrar de quem só consulta
// (Descrição, Código e as três do produto), GET /api/pedidos-consulta/produtos: os produtos do cadastro que aparecem nos
// pedidos da cerca da pessoa ({sku, name}; o nome vazio com a Descrição fechada) e os valores das colunas que o grupo
// abre (`regras`, null quando a conta falhou no servidor). Lido só com um desses Filtrar aberto ou ligado, uma vez até
// o Atualizar (e a releitura de cada minuto, que não roda com menu aberto). Enquanto relê, o de antes continua.
const PV_CATALOGO_ROTA='/api/pedidos-consulta/produtos';
function pvCatalogoEnsure({force=false}={}){
 if(!force&&pvRules.from==='consulta'&&pvRules.promise)return pvRules.promise;
 pvRules.from='consulta';const seq=++pvRules.seq;pvRules.state='loading';
 pvRules.promise=fetch(PV_CATALOGO_ROTA,{credentials:'same-origin',headers:{Accept:'application/json'}}).then(async r=>{
  const d=r.ok?await r.json().catch(()=>null):null;if(!d||!Array.isArray(d.produtos))throw new Error(String(r.status));
  const regras=d.regras&&typeof d.regras==='object'?d.regras:null;
  if(seq===pvRules.seq)pvRules={...pvRules,state:regras?'ok':'erro',produtos:regras||{},catalogo:d.produtos.filter(p=>p&&typeof p.sku==='string'&&p.sku),catalogoErro:false,lower:null,values:null};
  return seq===pvRules.seq&&!!regras;
 }).catch(()=>{if(seq===pvRules.seq)pvRules={...pvRules,state:'erro',catalogoErro:true,lower:null,values:null};return false;})
  .finally(()=>{if(seq===pvRules.seq)pvDepsArrived();});
 return pvRules.promise;
}
function pvRuleOf(sku){
 // 16/12/2026: quem só consulta recebe as regras prontas com a lista (POST /api/pedidos-consulta/lista com `regras`),
 // por código do item, só das colunas que o grupo dela abre (services/pedidos_consulta.regras_da_pagina). 17/12/2026:
 // sem ela, as do catálogo do Filtrar (pvCatalogoEnsure: pelo código exato do cadastro).
 if(pvConsulta()){const tem=(o,k)=>!!o&&typeof o==='object'&&Object.prototype.hasOwnProperty.call(o,k),r=storeSales?.regras,c=pvRules.produtos;return tem(r,sku)?r[sku]:tem(c,sku)?c[sku]:null;}
 const p=pvRules.produtos||{};if(p[sku])return p[sku];
 if(!pvRules.lower)pvRules.lower=new Map(Object.entries(p).map(([k,v])=>[String(k).toLowerCase(),v]));
 return pvRules.lower.get(String(sku).toLowerCase())||null;
}
function pvCentro(sku){const r=pvRuleOf(sku),v=r?r.centro_custo??r.centro_custo_herdado:null;return v?String(v):'';}
function pvCondicoes(sku){const r=pvRuleOf(sku);return (Array.isArray(r?.condicao_nomes)?r.condicao_nomes:[]).map(n=>String(n??'').trim()).filter(Boolean);}
function pvCategoriaVenda(sku){return pvRuleOf(sku)?.categoria_venda||'';}
function pvRuleLabels(kind,sku){
 if(kind==='condicoes')return pvCondicoes(sku);
 const value=kind==='centro'?pvCentro(sku):pvCategoriaVenda(sku);
 return value?[value]:[];
}
// 17/12/2026: quem só consulta, o catálogo dos pedidos da cerca (o servidor já tirou o excluído).
const pvCatalog=()=>pvConsulta()?pvRules.catalogo||[]:(state?.products||[]).filter(p=>productStatusOf(p)!=='deleted');
function pvRuleValues(kind){
 pvRules.values??={};
 if(pvRules.values[kind])return pvRules.values[kind];
 const seen=new Set();
 for(const p of pvCatalog())for(const v of pvRuleLabels(kind,p.sku))seen.add(v);
 return pvRules.values[kind]=[...seen].sort(pvAZ);
}
// Os SKUs do cadastro que passam no filtro (os "Sem …" também viram SKUs): o ERP confere item a item,
// também dentro do kit.
function pvSkusByRule(kind,checked){
 const out=[];
 for(const p of pvCatalog()){
  const vals=pvRuleLabels(kind,p.sku);
  if(vals.length?vals.some(v=>checked.has(v)):checked.has('sem'))out.push(String(p.sku));
 }
 return out;
}
function pvPorSku(kind){
 const out={};
 for(const p of pvCatalog()){const v=pvRuleLabels(kind,p.sku).join(', ');if(v)out[p.sku]=v;}
 return out;
}

// ─── Chamado (DaVinci, POST /api/chamados/por-pedidos) ───────────────────────────────────────────
// Uma leitura por leitura do state (o Atualizar e a de cada minuto), só quando a coluna está à vista ou
// o filtro está aberto ou ligado. Aberto vence (o DaVinci já devolve assim).
let pvChamados={from:null,state:'',pedidos:{},index:new Map(),seq:0,promise:null};
function pvChamadosEnsure({force=false}={}){
 if(typeof davinciPost!=='function')return Promise.resolve(false);
 if(!force&&pvChamados.from===stateAt&&pvChamados.promise)return pvChamados.promise;
 pvChamados.from=stateAt;const seq=++pvChamados.seq;pvChamados.state='loading';
 pvChamados.promise=davinciPost('/api/chamados/por-pedidos',{numeros:null}).then(d=>{
  if(seq!==pvChamados.seq)return false;
  const pedidos=d&&typeof d.pedidos==='object'&&d.pedidos?d.pedidos:{},index=new Map();
  const put=(k,v)=>{if(k===null||k===undefined||k==='')return;const key=String(k),old=index.get(key);if(!old||old.estado!=='aberto'&&v.estado==='aberto')index.set(key,v);};
  for(const [k,v] of Object.entries(pedidos)){if(!v||typeof v!=='object')continue;put(k,v);put(v.pedido_bling,v);put(v.pedido_marketplace,v);}
  pvChamados={...pvChamados,state:'ok',pedidos,index};return true;
 },()=>{if(seq===pvChamados.seq)pvChamados={...pvChamados,state:'erro',pedidos:{},index:new Map()};return false;})
 .finally(()=>{if(seq===pvChamados.seq)pvDepsArrived();});
 return pvChamados.promise;
}
// Na consulta (10/12/2026): só os pedidos da página, pela rota da cerca (o pessoal do estoque não tem os Chamados).
// M-835: também o pedido só com o nº do marketplace (o chamado da devolução por peça é por ele); a rota acha por ele.
function pvChamadosConsultaEnsure(){
 if(typeof davinciPost!=='function'||!storeSales)return;
 const pares=(storeSales.items||[]).map(s=>{const numero=/^\d{1,20}$/.test(String(s.bling_number||''))?String(s.bling_number):null,marketplace=s.number?String(s.number).trim().slice(0,60):null;return {numero,marketplace};}).filter(p=>p.numero||p.marketplace);
 const key=`consulta|${pares.map(p=>p.numero||`m:${p.marketplace}`).sort().join(',')}`;
 if(key===pvChamados.from)return;
 const seq=++pvChamados.seq;pvChamados.from=key;pvChamados.state=pvChamados.state==='ok'?'ok':'loading';
 if(!pares.length){pvChamados={...pvChamados,state:'ok',pedidos:{},index:new Map()};return;}
 davinciPost('/api/pedidos-venda/chamados',{pedidos:pares}).then(d=>{
  if(seq!==pvChamados.seq)return;
  const pedidos=d&&typeof d.pedidos==='object'&&d.pedidos?d.pedidos:{},index=new Map();
  for(const [k,v] of Object.entries(pedidos)){if(!v||typeof v!=='object')continue;for(const n of [k,v.pedido_bling,v.pedido_marketplace])if(n!==null&&n!==undefined&&n!==''){const key2=String(n),old=index.get(key2);if(!old||old.estado!=='aberto'&&v.estado==='aberto')index.set(key2,v);}}
  pvChamados={...pvChamados,state:'ok',pedidos,index};
 }).catch(()=>{if(seq===pvChamados.seq)pvChamados={...pvChamados,state:'erro',pedidos:{},index:new Map()};})
 .finally(()=>{if(seq===pvChamados.seq&&pvOnList())pvRender();});
}
const pvChamadoOf=s=>pvChamados.index.get(String(s.bling_number??''))||pvChamados.index.get(String(s.number??''))||null;
// Contrato §8: as três marcadas = sem filtro; com "Sem chamado", tira os de estado desmarcado; sem ele,
// só os de estado marcado (com o número do sistema e o do marketplace de cada um).
function pvChamadoFiltro(){
 const checked=new Set(pvLayoutChecked('chamado')),sem=checked.has('sem'),nums=new Set();
 for(const [k,v] of Object.entries(pvChamados.pedidos)){
  if(!v||typeof v!=='object')continue;
  const hit=checked.has(v.estado==='aberto'?'aberto':'resolvido');
  if(sem?!hit:hit)for(const n of [k,v.pedido_bling,v.pedido_marketplace])if(n!==null&&n!==undefined&&n!=='')nums.add(String(n));
 }
 return sem?{incluir:null,excluir:[...nums]}:{incluir:[...nums],excluir:null};
}
function pvChamadosPorNumero(){
 const out={};
 for(const [k,v] of Object.entries(pvChamados.pedidos)){if(!v||typeof v!=='object')continue;const n=String(v.pedido_bling||k),estado=v.estado==='aberto'?'Aberto':'Encerrado';if(out[n]!=='Aberto')out[n]=estado;}
 return out;
}
// ─── Status na plataforma (DaVinci, POST /api/pedidos-venda/logistica) ───────────────────────────
// 01/12/2026: o que a Logística guarda de cada pedido (status na plataforma e localização), lido só para
// os pedidos da página à vista, a cada leitura do state. Os da leitura anterior ficam na tela até a nova
// chegar (a célula não pisca a cada minuto). Pedido sem caso lá (cancelado, cópia antiga) mostra o status
// que o ERP leu na conta; com a rota fora do ar, o mesmo, e a célula não abre painel.
let pvStatus={key:'',state:'',pedidos:{},envios:{},seq:0};
function pvStatusEnsure(){
 if(typeof davinciPost!=='function'||!storeSales)return;
 const numeros=[...new Set((storeSales.items||[]).map(s=>String(s.bling_number||'')).filter(n=>/^\d{1,20}$/.test(n)))].sort();
 const key=`${stateAt?.getTime?.()||''}|${numeros.join(',')}`;
 if(key===pvStatus.key)return;
 // Lido antes do primeiro estado (a lista chegou antes dele): vale para ele, não é lido de novo.
 if(stateAt&&pvStatus.state!=='erro'&&pvStatus.key===`|${numeros.join(',')}`){pvStatus.key=key;return;}
 const seq=++pvStatus.seq;
 if(!numeros.length){pvStatus={key,state:'ok',pedidos:{},envios:{},seq};return;}
 pvStatus={...pvStatus,key,state:pvStatus.state==='ok'?'ok':'loading',seq};
 davinciPost('/api/pedidos-venda/logistica',{numeros}).then(d=>{
  if(seq!==pvStatus.seq)return;
  if(!d||typeof d.pedidos!=='object'||!d.pedidos)throw new Error('formato');
  pvStatus={...pvStatus,state:'ok',pedidos:d.pedidos,envios:d.envios&&typeof d.envios==='object'?d.envios:{}};
 }).catch(()=>{if(seq===pvStatus.seq)pvStatus={...pvStatus,state:'erro',pedidos:{},envios:{}};})
 .finally(()=>{if(seq===pvStatus.seq&&pvOnList())pvRender();});
}
const pvStatusOf=s=>{const c=s?.bling_number?pvStatus.pedidos[String(s.bling_number)]:null;return c&&typeof c==='object'?c:null;};
// A coluna Localização (09/12/2026): a dica da linha dela no Layout diz de onde o texto vem.
const PV_LOCALIZACAO_DICA='Onde o envio está: o último movimento dos Correios ou, sem Correios, a situação do envio na plataforma (não o local físico)';
// O texto da célula: o da Logística; sem caso, o que o ERP leu na conta (nas cópias ele vem vazio).
const pvStatusTexto=s=>String(pvStatusOf(s)?.status||s?.status_nome||'');
// O modo de envio do pedido ({modo, nome, detalhe, fonte}), ou null quando ninguém disse.
const pvEnvioOf=s=>{const e=s?.bling_number?pvStatus.envios?.[String(s.bling_number)]:null;return e&&typeof e==='object'&&e.nome?e:null;};
const pvEnvioDica=e=>e.fonte==='cadastro'?`${e.nome}: pelo cadastro da conta (a plataforma não informa o envio deste pedido)`:`${e.nome}${e.detalhe?`: a plataforma informa "${e.detalhe}"`:''}`;
// ─── Etiqueta, Impressão, Horário de corte e vídeos (DaVinci, POST /api/pedidos-venda/expedicao) ──
// 08/12/2026: o que o Controle de Estoque mostra de cada pedido (a hora em que a etiqueta ficou pronta, a da
// impressão, o "despachar até" da plataforma e o vídeo da embalagem) e o vídeo da abertura que a Devolução
// guarda. Uma leitura para os pedidos da página à vista, a cada leitura do state, e só com alguma dessas
// colunas ligada. Os da leitura anterior ficam na tela até a nova chegar. Só leitura: salvar o vídeo
// continua nas telas de origem. Sem a rota (API antiga ou fora do ar), as células ficam em "—" com o
// motivo na dica, e a Etiqueta segue com a palavra dela.
// M-836: e a Devolução (a data da devolução salva e, para a resposta inteira, `pode_iniciar`: o botão Iniciar).
const PV_EXP_COLUNAS=['imprimir','etiqueta','impressao','corte','video_envio','video_devolucao','devolucao'];
const PV_EXP_ERRO='Não foi possível ler este dado agora.';
let pvExp={key:'',state:'',pedidos:{},seq:0};
function pvExpEnsure(){
 if(typeof davinciPost!=='function'||!storeSales)return;
 const numeros=[...new Set((storeSales.items||[]).map(s=>String(s.bling_number||'')).filter(n=>/^\d{1,20}$/.test(n)))].sort();
 const key=`${stateAt?.getTime?.()||''}|${numeros.join(',')}`;
 if(key===pvExp.key)return;
 // Lido antes do primeiro estado (a lista chegou antes dele): vale para ele, não é lido de novo.
 if(stateAt&&pvExp.state!=='erro'&&pvExp.key===`|${numeros.join(',')}`){pvExp.key=key;return;}
 const seq=++pvExp.seq;
 if(!numeros.length){pvExp={key,state:'ok',pedidos:{},seq};return;}
 pvExp={...pvExp,key,state:pvExp.state==='ok'?'ok':'loading',seq};
 davinciPost('/api/pedidos-venda/expedicao',{numeros}).then(d=>{
  if(seq!==pvExp.seq)return;
  if(!d||typeof d.pedidos!=='object'||!d.pedidos)throw new Error('formato');
  pvExp={...pvExp,state:'ok',pedidos:d.pedidos,podeIniciar:d.pode_iniciar===true};
 }).catch(()=>{if(seq===pvExp.seq)pvExp={...pvExp,state:'erro',pedidos:{}};})
 .finally(()=>{if(seq===pvExp.seq&&pvOnList())pvRender();});
}
// Depois de imprimir, lê de novo (a Impressão ganha a hora): a 1ª impressão é carimbada quando o PDF abre.
let pvExpRelerEm=0;
function pvExpReler(ms=1500){
 clearTimeout(pvExpRelerEm);
 pvExpRelerEm=setTimeout(()=>{pvExp={...pvExp,key:''};if(pvOnList()&&PV_EXP_COLUNAS.some(pvShown))pvExpEnsure();},ms);
}
const pvExpOf=s=>{const x=s?.bling_number?pvExp.pedidos[String(s.bling_number)]:null;return x&&typeof x==='object'?x:null;};
// A célula sem o dado: "—" e, se a leitura falhou, o motivo na dica.
const pvExpVazio=()=>`<td${pvExp.state==='erro'?pvTip(PV_EXP_ERRO):''}>${pvDash}</td>`;
// As horas vêm em UTC; a tela mostra as de Brasília em qualquer computador.
const PV_BRASILIA=new Intl.DateTimeFormat('pt-BR',{timeZone:'America/Sao_Paulo',day:'2-digit',month:'2-digit',year:'numeric',hour:'2-digit',minute:'2-digit',hourCycle:'h23'});
function pvQuando(iso){
 const t=new Date(iso);if(!iso||Number.isNaN(t.getTime()))return null;
 const p=Object.fromEntries(PV_BRASILIA.formatToParts(t).map(x=>[x.type,x.value]));
 return {dia:`${p.day}/${p.month}`,ano:p.year,hora:`${p.hour}:${p.minute}`};
}
const pvDiaHora=iso=>{const q=pvQuando(iso);return q?`${q.dia} ${q.hora}`:'';};
const pvDiaAnoHora=iso=>{const q=pvQuando(iso);return q?`${q.dia}/${q.ano} ${q.hora}`:'';};
// Como no Controle de Estoque: só a hora quando foi hoje; com o dia na frente quando foi em outro.
function pvHoraCurta(iso){const q=pvQuando(iso),hoje=pvQuando(new Date());return !q?'':hoje&&q.dia===hoje.dia&&q.ano===hoje.ano?q.hora:`${q.dia} ${q.hora}`;}
// A hora em que a etiqueta ficou pronta, em cinza ao lado da palavra da Etiqueta.
function pvEtiquetaHora(s){
 const em=pvExpOf(s)?.etiqueta_em,hora=em?pvHoraCurta(em):'';
 return hora?`<span class="pv-cinza" data-pv-etiqueta-hora title="${esc(`Etiqueta pronta desde ${pvDiaAnoHora(em)}`)}">${esc(hora)}</span>`:'';
}
// O horário de corte: de onde veio (a agenda da conta no Mercado Livre ou o prazo da plataforma).
function pvCorteDica(x,atrasado){
 const ag=x.corte_agenda,quando=pvDiaAnoHora(x.corte);
 const origem=ag&&ag.envie_ate&&ag.vendido_ate?`Agenda da conta no Mercado Livre: envie até ${ag.envie_ate} o que foi vendido até ${ag.vendido_ate}`:`Despachar até ${quando} (prazo da plataforma)`;
 return atrasado?`${origem} · o horário passou e o pedido ainda não saiu`:origem;
}
const pvLinkOk=v=>typeof v==='string'&&/^https?:\/\/\S+$/i.test(v);
function pvVideoCell(s,qual){
 const v=pvExpOf(s)?.[qual];if(!v||!pvLinkOk(v.link))return pvExpVazio();
 let dica='Abrir o vídeo da abertura do pacote que voltou (guardado na Devolução)';
 if(qual==='video_envio'){
  const salvo=`${v.em?` em ${pvDiaAnoHora(v.em)}`:''}${v.por?` por ${v.por}`:''}`;
  dica=v.origem==='controle_estoque'?`Abrir o vídeo da embalagem (salvo no Controle de Estoque${salvo})`:`Abrir o vídeo da embalagem (guardado na Devolução${salvo})`;
 }
 return `<td><a class="pv-selo" data-pv-video="${qual}" href="${esc(v.link)}" target="_blank" rel="noopener noreferrer" title="${esc(dica)}">Abrir</a></td>`;
}
// ─── Nota (M-808, DaVinci, POST /api/notas-fiscais/pos-vendas/notas-produto) ──────────────────────
// A NF produto de cada pedido da página, a MESMA da Notas fiscais / Faturamento NF (o `nf_produto` do Pós Vendas do
// DaVinci, casando pelo número do pedido no Bling e, sem ele, pelo número na plataforma: o "Pedido marketplace"). Uma
// leitura para os pedidos da página à vista, só com a coluna ligada; de novo só quando a página muda ou no Atualizar
// (a nota não muda a cada minuto) e, depois de uma falha (não a da permissão), no 1º desenho do minuto seguinte. Os da leitura anterior ficam na
// tela até a nova chegar. Sem a permissão ou fora do ar: "—" com o motivo na dica. Os botões baixam pelas rotas de
// sempre (GET /api/notas-fiscais/pos-vendas/nota/<id>/xml e /pdf).
const PV_NOTA_ROTA='/api/notas-fiscais/pos-vendas/notas-produto';
const PV_NOTA_ERRO='Não foi possível ler a nota agora. Clique em Atualizar para tentar de novo.';
const PV_NOTA_SEM_PERMISSAO='Sem a permissão Notas fiscais "ver" no DaVinci.';
const PV_NOTA_SEM_LEITURA='Envio longe dos outros pedidos desta página: a nota não foi lida. Filtre por período para ver.';
const PV_NOTA_DE_NOVO=60000;
let pvNf={key:'',state:'',erro:'',erroEm:0,pedidos:{},porBling:{},semLeitura:new Set(),seq:0,gen:0};
const pvNfNumeros=()=>[...new Set((storeSales?.items||[]).filter(s=>!pvPresencial(s)).map(s=>String(s.number??'').trim()).filter(n=>n&&n.length<=60))].sort();
const pvNfObj=v=>v&&typeof v==='object'&&!Array.isArray(v)?v:{};
function pvNfEnsure(){
 if(!storeSales)return;
 const numeros=pvNfNumeros(),key=`${pvNf.gen}|${numeros.join(',')}`;
 if(key===pvNf.key&&!(pvNf.state==='erro'&&pvNf.erro!==PV_NOTA_SEM_PERMISSAO&&Date.now()-pvNf.erroEm>=PV_NOTA_DE_NOVO))return;
 const seq=++pvNf.seq;
 if(!numeros.length){pvNf={...pvNf,key,state:'ok',pedidos:{},porBling:{},semLeitura:new Set(),seq};return;}
 pvNf={...pvNf,key,state:pvNf.state==='ok'?'ok':'loading',seq};
 fetch(PV_NOTA_ROTA,{method:'POST',credentials:'same-origin',headers:{'Content-Type':'application/json',Accept:'application/json'},body:JSON.stringify({numeros})})
 .then(async r=>{
  if(!r.ok)throw new Error(r.status===403?PV_NOTA_SEM_PERMISSAO:PV_NOTA_ERRO);
  const d=await r.json();
  if(!d||typeof d.pedidos!=='object'||!d.pedidos)throw new Error(PV_NOTA_ERRO);
  if(seq!==pvNf.seq)return;
  pvNf={...pvNf,state:'ok',erro:'',pedidos:d.pedidos,porBling:pvNfObj(d.por_bling),semLeitura:new Set(Array.isArray(d.sem_leitura)?d.sem_leitura.map(String):[])};
 }).catch(e=>{if(seq===pvNf.seq)pvNf={...pvNf,state:'erro',erro:e?.message===PV_NOTA_SEM_PERMISSAO?PV_NOTA_SEM_PERMISSAO:PV_NOTA_ERRO,erroEm:Date.now(),pedidos:{},porBling:{},semLeitura:new Set()};})
 .finally(()=>{if(seq===pvNf.seq&&pvOnList())pvRender();});
}
// A nota do pedido do Bling da linha (num reenvio, cada linha fica com a sua; o que ainda não saiu, sem nota). A linha
// sem número do Bling fica com a do número na plataforma (o DaVinci só a manda quando ele é de um pedido só do Bling).
const pvNfOf=s=>{
 if(pvPresencial(s))return null;
 const ok=n=>n&&typeof n==='object'&&n.nota_id?n:null;
 return s?.bling_number?ok(pvNf.porBling[String(s.bling_number).trim()]):ok(pvNf.pedidos[String(s?.number??'').trim()]);
};
const pvCnpj=v=>{const d=String(v??'').replace(/\D/g,'');return d.length===14?`${d.slice(0,2)}.${d.slice(2,5)}.${d.slice(5,8)}/${d.slice(8,12)}-${d.slice(12)}`:String(v??'');};
// A dica: "NF produto 1355 · COMERCIAL NASCIMENTO · CNPJ 67.568.697/0001-72" (e, casada pelo CPF, como a Notas fiscais diz).
const pvNfDica=n=>['NF produto '+(n.numero||pvDash),n.emitente||'',n.cnpj?'CNPJ '+pvCnpj(n.cnpj):'',n.via==='cpf'?'≈ casada pelo CPF do destinatário':''].filter(Boolean).join(' · ');
function pvNfCell(s){
 const n=pvNfOf(s);
 if(!n)return `<td${pvNf.state==='erro'?pvTip(pvNf.erro||PV_NOTA_ERRO):pvNf.semLeitura.has(String(s?.number??'').trim())?pvTip(PV_NOTA_SEM_LEITURA):''}>${pvDash}</td>`;
 // Os botões sem dica própria: a da célula (a nota) aparece em qualquer ponto dela.
 const botao=(arq,texto,rotulo)=>`<button type="button" class="pv-selo" data-pv-nota="${arq}" data-pv-nota-id="${esc(n.nota_id)}" data-pv-nota-numero="${esc(n.numero||'')}" aria-label="${esc(`${rotulo} da NF produto ${n.numero||''}`.trim())}">${texto}</button>`;
 return `<td title="${esc(pvNfDica(n))}" data-pv-nota-celula><span class="pv-nota">${botao('xml','XML','Baixar o XML')}${n.xml_guardado===true?botao('pdf','PDF','Baixar a DANFE (PDF)'):''}</span></td>`;
}
// O clique baixa o arquivo (o mesmo da Notas fiscais), com o motivo do DaVinci quando não dá.
let pvNfBaixando='';
async function pvNfBaixar(arq,id,numero){
 const chave=`${arq}:${id}`;if(pvNfBaixando===chave)return;pvNfBaixando=chave;
 const nome=arq==='pdf'?'PDF':'XML';
 try{
  let r;try{r=await fetch(`/api/notas-fiscais/pos-vendas/nota/${encodeURIComponent(id)}/${arq}`,{credentials:'same-origin'});}catch(_){message(`${nome} da nota ${numero}: sem resposta do DaVinci. Tente de novo.`,true);return;}
  if(!r.ok){const d=await r.json().catch(()=>null),det=d?.detail;message(`${nome} da nota ${numero}: ${(det&&typeof det==='object'?det.message||det.code:det)||'não foi possível baixar agora.'}`,true);return;}
  await downloadBlob(r,arq==='pdf'?`DANFE_NF_${numero||id}.pdf`:`NF_${numero||id}.xml`);
 }finally{if(pvNfBaixando===chave)pvNfBaixando='';}
}
document.addEventListener('click',e=>{
 const b=e.target.closest?.('[data-pv-nota]');if(!b||!pvOnList())return;
 e.preventDefault();e.stopPropagation();
 pvNfBaixar(b.dataset.pvNota==='pdf'?'pdf':'xml',b.dataset.pvNotaId,b.dataset.pvNotaNumero);
},true);
// ─── Reembolso (M-696, DaVinci, POST /api/pedidos-venda/reembolso) ──────────────────────────────
// 10/12/2026: o custo_manutencao do lançamento Manutenção do pedido na Devolução (a tabela devolutions), o
// mesmo número da Devolução, da subaba Manutenção (M-694) e do débito da tela Reembolso. Lido sempre de lá,
// sem cópia no pedido: uma leitura para os pedidos da página à vista, a cada leitura do state (o Atualizar
// traz o valor novo), e só com a coluna ligada, como o Horário de corte (pvExpEnsure). A página manda o número
// do sistema e o do marketplace de cada pedido (o lançamento guarda os dois, como o Chamado) e a célula procura
// pelo do sistema primeiro. Os da leitura anterior ficam na tela até a nova chegar. Sem a rota (API antiga ou
// fora do ar), "—" com o motivo na dica. O Excel lê todos os pedidos com valor (pvReembolsosTodos).
const PV_REEMBOLSO_ROTA='/api/pedidos-venda/reembolso';
// M-751 (11/12/2026, Prévia 142, Parte F: "a coluna reembolso passa a somar todos os reembolsos dos pedidos"): o
// valor passa a ser a SOMA COM SINAL dos reembolsos do pedido na tabela nova (o custo da Manutenção entra porque
// vira linha lá, negativo). Negativo vermelho, positivo verde. A célula inteira é clicável e parece texto
// (pv-link): abre a janela "Reembolsos do pedido <nº>" (pedidos2-reembolsos.js: prPedidoAbrir).
const PV_REEMBOLSO_DICA='Soma dos reembolsos do pedido (subaba Reembolsos)';
const PV_REEMBOLSO_ERRO='Não foi possível ler o Reembolso agora.';
// O valor com o sinal na frente (-70,00; o pvMoney é do Total, sem sinal).
const pvComSinal=v=>Number(v).toLocaleString('pt-BR',{minimumFractionDigits:2,maximumFractionDigits:2});
let pvReemb={key:'',state:'',valores:new Map(),seq:0};
const pvNumerosDaPagina=()=>[...new Set((storeSales?.items||[]).flatMap(s=>[s.bling_number,s.number]).map(n=>String(n??'').trim()).filter(n=>n&&n.length<=60))].sort();
// {chave: {valor, pedido_bling, pedido_marketplace}} → número (do sistema ou do marketplace) → valor.
function pvReembolsoValores(d){
 if(!d||typeof d.pedidos!=='object'||!d.pedidos)throw new Error('formato');
 const valores=new Map(),put=(n,v)=>{if(n!==null&&n!==undefined&&n!=='')valores.set(String(n),v);};
 for(const [k,p] of Object.entries(d.pedidos)){
  const v=Number(p?.valor);if(!p||typeof p!=='object'||p.valor===null||p.valor===undefined||!Number.isFinite(v))continue;
  put(k,v);put(p.pedido_bling,v);put(p.pedido_marketplace,v);
 }
 return valores;
}
function pvReembolsoEnsure(){
 if(typeof davinciPost!=='function'||!storeSales)return;
 const numeros=pvNumerosDaPagina(),key=`${stateAt?.getTime?.()||''}|${numeros.join(',')}`;
 if(key===pvReemb.key)return;
 // Lido antes do primeiro estado (a lista chegou antes dele): vale para ele, não é lido de novo.
 if(stateAt&&pvReemb.state!=='erro'&&pvReemb.key===`|${numeros.join(',')}`){pvReemb.key=key;return;}
 const seq=++pvReemb.seq;
 if(!numeros.length){pvReemb={key,state:'ok',valores:new Map(),seq};return;}
 pvReemb={...pvReemb,key,state:pvReemb.state==='ok'?'ok':'loading',seq};
 davinciPost(PV_REEMBOLSO_ROTA,{numeros}).then(d=>{
  if(seq!==pvReemb.seq)return;
  pvReemb={...pvReemb,state:'ok',valores:pvReembolsoValores(d)};
 }).catch(()=>{if(seq===pvReemb.seq)pvReemb={...pvReemb,state:'erro',valores:new Map()};})
 .finally(()=>{if(seq===pvReemb.seq&&pvOnList())pvRender();});
}
// O valor do pedido (pelo número do sistema, depois pelo do marketplace), ou null sem valor digitado.
function pvReembolsoOf(s){
 for(const n of [s?.bling_number,s?.number]){const k=String(n??'').trim();if(k&&pvReemb.valores.has(k))return pvReemb.valores.get(k);}
 return null;
}
// O Excel: todos os pedidos com valor ({número: valor}), lidos na hora (a lista filtrada passa de uma página).
async function pvReembolsosTodos(){
 let d;try{d=await davinciPost(PV_REEMBOLSO_ROTA,{numeros:null});}catch(_){throw new Error(PV_REEMBOLSO_ERRO);}
 try{return Object.fromEntries(pvReembolsoValores(d));}catch(_){throw new Error(PV_REEMBOLSO_ERRO);}
}
// ─── Os números da lista inteira para o "Filtrar" (M-913) ────────────────────────────────────────
// As células acima leem só a página à vista; o "Filtrar" vale na lista inteira. Reembolso: todos os pedidos com algum
// reembolso (também com a soma zero). Vídeo envio, Vídeo devolução e Devolução: POST /expedicao/numeros (M-910). O Status
// vem com a leitura da Logística (pvUrgEnsure, ?status=1). Uma leitura por leitura do state, só com o filtro ligado ou a
// caixa dele aberta, como o Chamado. `numeros` = {coluna: [números]}, ou null sem leitura que valha; os da leitura
// anterior ficam até a nova chegar (as contagens não piscam a cada minuto).
const PV_TODOS={
 expedicao:{colunas:['video_envio','video_devolucao','devolucao'],erro:'Não foi possível ler os vídeos e devoluções agora.',ler:()=>davinciPost('/api/pedidos-venda/expedicao/numeros',{}).then(d=>Object.fromEntries(PV_TODOS.expedicao.colunas.map(k=>{if(!Array.isArray(d?.[k]))throw new Error('formato');return [k,d[k].map(String)];})))},
 reembolso:{colunas:['reembolso'],erro:'Não foi possível ler os reembolsos agora.',ler:()=>davinciPost(PV_REEMBOLSO_ROTA,{numeros:null}).then(d=>({reembolso:[...pvReembolsoValores(d).keys()]}))},
};
const PV_STATUS_ERRO='Não foi possível ler o status agora.';
const pvTodosDe=key=>Object.keys(PV_TODOS).find(t=>PV_TODOS[t].colunas.includes(key));
let pvTodos=Object.fromEntries(Object.keys(PV_TODOS).map(t=>[t,{from:null,state:'',numeros:null,seq:0,promise:null}]));
// 17/12/2026: o menu Filtros (o de quem o grupo tirou o Layout: pvLayoutMenu) abre as mesmas caixas do Layout.
const pvMenuDosFiltrar=()=>pvMenu==='layout'||pvMenu==='filtros';
const pvCaixaAberta=key=>pvMenuDosFiltrar()&&pvLayoutOpen.has(key);
const pvFiltroUsado=key=>pvLayoutOn(key)||pvCaixaAberta(key);
function pvTodosEnsure(tipo,{force=false}={}){
 const t=pvTodos[tipo];
 if(typeof davinciPost!=='function')return Promise.resolve(false);
 if(!force&&t.from===stateAt&&t.promise)return t.promise;
 t.from=stateAt;const seq=++t.seq;t.state='loading';
 t.promise=PV_TODOS[tipo].ler().then(numeros=>{if(seq!==t.seq)return false;t.numeros=numeros;t.state='ok';return true;},()=>{if(seq===t.seq){t.numeros=null;t.state='erro';}return false;})
  .finally(()=>{if(seq===t.seq)pvDepsArrived();});
 return t.promise;
}
// Algo foi salvo na tela (reembolso, devolução): os números lidos antes não valem mais. Com o filtro em uso, lê na hora;
// senão, a próxima vez que a caixa abrir (ou o filtro ligar) lê de novo.
// 17/12/2026: quem só consulta não lê os números (o servidor lê a cada leitura da lista): com o filtro em uso, a lista é
// lida de novo (o corpo é o mesmo, então a chave é zerada).
function pvTodosVelho(tipo){
 if(pvConsulta()){if(PV_TODOS[tipo].colunas.some(pvFiltroUsado)){pvLoad={...pvLoad,key:null,error:''};loadStoreSales();}return;}
 pvTodos[tipo].from=null;pvTodos[tipo].promise=null;if(PV_TODOS[tipo].colunas.some(pvFiltroUsado))pvTodosEnsure(tipo,{force:true});
}
// O que falta para a lista com esses filtros ligados: null (nada), 'espera' ou {key, error} da leitura que falhou.
function pvTodosFalta(){
 let espera=false;
 // 17/12/2026: na consulta os números são do servidor (nada a esperar aqui); os casos do Status também (abaixo).
 if(!pvConsulta())for(const [tipo,{colunas,erro}] of Object.entries(PV_TODOS)){
  if(!colunas.some(pvLayoutOn))continue;
  if(pvTodos[tipo].from!==stateAt)pvTodosEnsure(tipo);
  if(pvTodos[tipo].state==='erro')return {key:`todos|${tipo}`,error:erro};
  if(pvTodos[tipo].state!=='ok')espera=true;
 }
 // 17/12/2026: quem só consulta não lê os casos (o servidor do DaVinci os põe): a lista não espera nada.
 if(pvLayoutOn('status')&&!pvConsulta()){
  pvUrgEnsure();
  if(pvUrg.lendo)espera=true;else if(!pvUrg.status)return {key:'status',error:PV_STATUS_ERRO};
 }
 return espera?'espera':null;
}
// O Excel da lista filtrada: espera as leituras e devolve a frase da que falhou ('' = todas em dia).
async function pvTodosProntos(){
 for(const [tipo,{colunas,erro}] of Object.entries(PV_TODOS))if(colunas.some(pvLayoutOn)&&!await pvTodosEnsure(tipo))return erro;
 if(pvLayoutOn('status')&&!pvConsulta()){pvUrgEnsure();while(pvUrg.lendo)await pvUrg.promise;if(!pvUrg.status)return PV_STATUS_ERRO;}
 return '';
}
// No corpo da lista (o contrato da Prévia 163): o filtro ligado e, com a caixa aberta e nada desmarcado, só o pedido da
// contagem (`quer` null; `fora` vazio). `contar:false` (o Excel): só os ligados. As duas marcadas = sem filtro.
const pvQuer=key=>{const sim=!pvOff[key].has('sim'),nao=!pvOff[key].has('nao');return sim&&nao?null:sim?'sim':nao?'nao':'nenhum';};
// 17/12/2026: quem só consulta manda só a escolha ({quer}): os números são do servidor.
function pvTodosNoCorpo(b,contar){
 const entra=key=>pvLayoutOn(key)||contar&&pvCaixaAberta(key),simNao={},consulta=pvConsulta();
 for(const key of PV_SIM_NAO){
  if(consulta){if(entra(key))simNao[key]={quer:pvQuer(key)};continue;}
  const numeros=pvTodos[pvTodosDe(key)].numeros?.[key];
  if(entra(key)&&(numeros||pvQuer(key)))simNao[key]={numeros:numeros||[],quer:pvQuer(key)};
 }
 if(Object.keys(simNao).length)b.sim_nao=simNao;
 // 17/12/2026: quem só consulta manda os casos vazios (o servidor do DaVinci põe os dele: pedidos_consulta.lista).
 if(entra('status')&&(pvConsulta()||pvUrg.status||pvOff.status.size))b.status_plataforma={casos:pvConsulta()?{}:pvUrg.status||{},fora:[...pvOff.status].sort()};
}
// O mesmo corpo sem o que só conta: fechar a caixa não lê a lista de novo (os pedidos são os mesmos).
function pvSemContar(body){
 const b={...body},simNao=Object.entries(b.sim_nao||{}).filter(([,v])=>v.quer);
 if(simNao.length)b.sim_nao=Object.fromEntries(simNao);else delete b.sim_nao;
 if(!b.status_plataforma?.fora.length)delete b.status_plataforma;
 return b;
}
// A nota da caixa enquanto a contagem não chega.
function pvTodosNota(key){
 const erro=key==='status'?!pvConsulta()&&!pvUrg.lendo&&pvUrg.comStatus&&!pvUrg.status:pvTodos[pvTodosDe(key)].state==='erro';
 if(erro)return 'Não foi possível ler agora.';
 const n=key==='status'?storeSales?.contagens?.status:storeSales?.contagens?.sim_nao?.[key];
 // 17/12/2026: na consulta, a lista que chegou sem a contagem (o servidor tirou a coluna que o grupo fechou) não fica
 // em "Carregando…".
 if(!n&&key!=='status'&&pvConsulta()&&storeSales&&!pvLoad.loading&&!pvLoad.waiting&&!pvLoad.error)return '';
 return n?'':pvLoad.error?'Não foi possível ler agora.':'Carregando…';
}
// ─── Logística (DaVinci, GET /api/pedidos-venda/logistica/urgentes) ──────────────────────────────
// 01/12/2026 (pedido do dono: "tem alguns que estão em problemas e tem que ter algo pra filtrar eles, por
// serem urgentes"; e, vista a fileira de etiquetas: "fica melhor um Logística ali que abre a checkbox pra
// marcar essas situações, do lado de Situação"): o filtro "Logística" da barra, logo depois de Situação,
// com uma caixinha por grupo que a Logística destaca nos cartões e no "Onde agir hoje" (Problemas sem
// chamado, Problemas, Sem regra, Divergência, Correios parados, Monitorar) e quantos pedidos há em cada.
// Com alguma marcada a lista mostra os pedidos desses grupos EM QUALQUER SITUAÇÃO (a lista abre em "Em
// aberto" e um pedido em Problemas nunca aparecia): o filtro Situação fica sem efeito (o botão dele perde o
// destaque e diz por quê) e mexer nele desmarca a Logística. Os outros filtros da barra seguem valendo.
// Os números vêm do DaVinci (uma leitura por leitura do state) e vão à lista do ERP em `numeros`. Sem a
// rota (API antiga) ou com ela fora do ar, o filtro não aparece.
// 03/12/2026: o filtro saiu da barra e foi para o Layout, na coluna "Logística" (o "Filtrar" dela), com as
// mesmas caixinhas, a mesma nota e a mesma regra (em qualquer situação; mexer na Situação desliga). A
// coluna diz os grupos de cada pedido. Sem a leitura do DaVinci, o "Filtrar" diz que não deu para ler.
// `lendo`: uma leitura em curso. O filtro segue com os grupos da leitura anterior; a lista com alguma
// caixinha marcada espera a nova (não pede com os números velhos e de novo com os novos).
// 02/12/2026: a mesma leitura traz os pedidos Flex (`flex`: quantos e os números), para o filtro
// "Envio" (pedido do dono: "talvez seria interessante adicionar um filtro de flex também, para ver
// esses pedidos em específico"). Diferente da Logística, ele vale JUNTO com a Situação e os outros.
// `envio`: as opções do filtro "Envio" ({chave, nome, dica, numeros} de cada modo; a Agência vem com
// `resto` e sem números: é "todos menos os dos outros") e `fora`, os números que não são de nenhuma
// opção desta pessoa. A API de antes só mandava os pedidos Flex (`flex`): fica só essa opção.
// M-913: `status` = {texto da coluna Status na plataforma: [números do sistema]} de todos os casos, para o "Filtrar" dela.
// Leva a Logística inteira, então só é pedido (?status=1, `comStatus`) com o filtro ligado ou a caixa aberta; ligado no
// meio do state, a leitura é refeita. null = não pedido, ou não veio.
let pvUrg={from:null,state:'',grupos:[],envio:null,status:null,comStatus:false,seq:0,lendo:false,promise:null},pvLogistica=new Set(),pvEnvio=new Set();
function pvEnvioDe(d){
 const lista=a=>Array.isArray(a)?a.map(String):[];
 if(d.envio&&Array.isArray(d.envio.opcoes)){
  const opcoes=d.envio.opcoes.filter(o=>o&&typeof o.chave==='string'&&o.chave&&(o.resto===true||Array.isArray(o.numeros)))
   .map(o=>({chave:o.chave,nome:String(o.nome||o.chave),dica:String(o.dica||''),resto:o.resto===true,numeros:lista(o.numeros)}));
  return opcoes.length?{opcoes,fora:lista(d.envio.fora)}:null;
 }
 if(d.flex&&Array.isArray(d.flex.numeros))return {opcoes:[{chave:'flex',nome:'Flex',dica:PV_ENVIO_FLEX_DICA,resto:false,numeros:lista(d.flex.numeros)}],fora:[]};
 return null;
}
const pvStatusDe=d=>d.status&&typeof d.status==='object'&&!Array.isArray(d.status)?Object.fromEntries(Object.entries(d.status).filter(([,n])=>Array.isArray(n)).map(([t,n])=>[t,n.map(String)])):null;
const PV_ENVIO_FLEX_DICA='Pedidos que a plataforma mandou pelo Flex (Mercado Livre e Shopee Entrega Direta).';
const PV_ENVIO_NOTA='Vale junto com a Situação e os outros filtros.';
function pvUrgEnsure({force=false}={}){
 // 17/12/2026: quem só consulta nunca pede os casos do Status (o servidor não os manda a ela: pvTodosNoCorpo).
 const comStatus=!pvConsulta()&&pvFiltroUsado('status');
 // 16/12/2026: quem só consulta não tem o estado do ERP (stateAt fica vazio): a coluna Monitorar relê a cada minuto,
 // como a lista dela.
 const marca=pvConsulta()?`consulta:${Math.floor(Date.now()/60000)}`:stateAt;
 if(!force&&pvUrg.from===marca&&(pvUrg.comStatus||!comStatus))return;
 pvUrg.from=marca;const seq=++pvUrg.seq;pvUrg.lendo=true;pvUrg.comStatus=comStatus;if(pvUrg.state!=='ok')pvUrg.state='loading';
 pvUrg.promise=fetch(`/api/pedidos-venda/logistica/urgentes${comStatus?'?status=1':''}`,{credentials:'same-origin',headers:{Accept:'application/json'}})
  .then(r=>r.ok?r.json():Promise.reject(new Error(String(r.status))))
  .then(d=>{
   if(seq!==pvUrg.seq)return;
   if(!d||!Array.isArray(d.grupos))throw new Error('formato');
   const grupos=d.grupos.filter(g=>g&&typeof g.chave==='string'&&g.chave&&Array.isArray(g.numeros))
    .map(g=>({chave:g.chave,nome:String(g.nome||g.chave),dica:String(g.dica||''),grave:g.grave===true,pedidos:Number(g.pedidos)||0,numeros:g.numeros.map(String)}));
   pvUrg={...pvUrg,state:'ok',grupos,envio:pvEnvioDe(d),status:comStatus?pvStatusDe(d):null,lendo:false};
  })
  .catch(()=>{if(seq===pvUrg.seq)pvUrg={...pvUrg,state:'erro',grupos:[],envio:null,status:null,lendo:false};})
  .finally(()=>{if(seq===pvUrg.seq)pvDepsArrived();});
}
// 03/12/2026: os grupos de cada pedido, para a coluna Logística (refeito a cada leitura dos grupos). O
// caso vem pelo número do sistema ou, sem ele, pelo do marketplace; a lista do ERP aceita os dois em
// `numeros`, então a célula junta os grupos achados pelos dois (o mesmo pedido pode ter dois casos), na
// ordem do filtro.
let pvGruposIdx={de:null,mapa:new Map()};
function pvGruposDoPedido(s){
 if(pvGruposIdx.de!==pvUrg.grupos){
  const mapa=new Map();
  for(const g of pvUrg.grupos)for(const n of g.numeros){const lista=mapa.get(n);if(lista)lista.push(g);else mapa.set(n,[g]);}
  pvGruposIdx={de:pvUrg.grupos,mapa};
 }
 const mapa=pvGruposIdx.mapa,achados=new Set([...(s?.bling_number&&mapa.get(String(s.bling_number))||[]),...(s?.number&&mapa.get(String(s.number))||[])]);
 return achados.size?pvUrg.grupos.filter(g=>achados.has(g)):[];
}
// Os números dos pedidos dos grupos marcados (sem repetir), ou null sem nenhum marcado.
function pvLogisticaNumeros(){
 if(!pvLogistica.size)return null;
 return [...new Set(pvUrg.grupos.filter(g=>pvLogistica.has(g.chave)).flatMap(g=>g.numeros))].sort();
}
// O filtro "Envio" em números, ou null sem nada marcado. Sem a Agência entre os marcados: `numeros`,
// os pedidos dos modos marcados. Com a Agência: `fora`, os pedidos dos modos DESMARCADOS (e os que não
// são de nenhuma opção), que a lista deixa de mostrar; tudo marcado e nada de fora = sem filtro.
function pvEnvioFiltro(){
 if(!pvEnvio.size||!pvUrg.envio)return null;
 const {opcoes,fora}=pvUrg.envio,de=lista=>[...new Set(lista.flatMap(o=>o.numeros))];
 if(opcoes.some(o=>o.resto&&pvEnvio.has(o.chave))){
  const tirar=[...new Set([...de(opcoes.filter(o=>!o.resto&&!pvEnvio.has(o.chave))),...fora])].sort();
  return tirar.length?{fora:tirar}:null;
 }
 return {numeros:de(opcoes.filter(o=>pvEnvio.has(o.chave))).sort()};
}
// ─── Os grupos do Flex dentro do filtro Situação (03/12/2026) ────────────────────────────────────
// Pedido do dono: "bota as situações do flex lá em situação também, na checkbox separa por um flex dentro
// desse select box que abre". São os cartões da vista Pedidos Flex (A acompanhar, Sem regra, Monitorar,
// Problemas, Com chamado), embaixo das situações, depois do título "Flex". Os casos vêm da mesma leitura
// da vista (flex-pedidos.js: GET /api/logistica?envio=flex), refeita a cada leitura do state para quem
// vê o Flex; sem o acesso o grupo não aparece. Com algum marcado a lista mostra os pedidos Flex desses
// grupos EM QUALQUER SITUAÇÃO (como a Logística): as situações de cima ficam sem efeito e mexer nelas
// desmarca o Flex. Contam (e filtram) os casos a acompanhar, como a vista abre: os que a regra já
// resolveu ficam de fora.
const PV_FLEX_GRUPOS=[['acompanhar','A acompanhar','Pedidos Flex que ainda pedem atenção (fora os que a regra já resolveu)'],['sem_regra','Sem regra (decidir)','Combinação que nenhuma regra da aba Status cobre'],['monitorar','Monitorar','A regra da aba Status pede acompanhar'],['problemas','Problemas','Pedidos Flex na situação Problemas'],['chamado','Com chamado','Tem protocolo ou chamado na aba Chamados']];
const PV_FLEX_NOTA='Os grupos do Flex marcados aparecem em qualquer situação.';
let pvFlexGrupos=new Set(),pvFlexDe=null;
const pvFlexVe=()=>typeof flexAcesso!=='undefined'&&flexAcesso.ok===true&&typeof fpCarregarTudo==='function';
function pvFlexEnsure(){
 if(!pvFlexVe()||pvFlexDe===stateAt)return;
 pvFlexDe=stateAt;fpPedida=true;fpCarregarTudo();
}
const pvFlexNoGrupo=(c,k)=>!fpEscondido(c)&&(k==='acompanhar'||fpNoCartao(c,k));
// Cada grupo com os números (do sistema) dos pedidos dele; vazio enquanto os casos não foram lidos.
function pvFlexOpcoes(){
 if(!pvFlexVe()||!fpLido)return [];
 return PV_FLEX_GRUPOS.map(([chave,nome,dica])=>({chave,nome,dica,numeros:[...new Set(fpRows.filter(c=>pvFlexNoGrupo(c,chave)).map(c=>String(c.pedido_bling||'')).filter(n=>/^\d{1,20}$/.test(n)))].sort()}));
}
// Os números dos pedidos dos grupos do Flex marcados (sem repetir), ou null sem nenhum marcado.
function pvFlexNumeros(){
 if(!pvFlexGrupos.size)return null;
 return [...new Set(pvFlexOpcoes().filter(o=>pvFlexGrupos.has(o.chave)).flatMap(o=>o.numeros))].sort();
}
// Os casos do Flex chegaram (ou falharam): a lista que esperava por eles sai e o menu ganha as contagens.
function pvFlexChegou(){if(!pvOnList())return;if(pvFlexGrupos.size)loadStoreSales();pvRender();}
const PV_LOGISTICA_NOTA='Os marcados aparecem em qualquer situação.';
const PV_SITUACAO_SEM_EFEITO='Com o filtro Logística ligado (no Layout), a lista mostra esses pedidos em qualquer situação. Mexer aqui desliga o filtro Logística.';
const PV_LOGISTICA_DICA='Pedidos que a Logística destaca: problemas, sem regra, divergência, Correios parados e monitorar';
const pvNeedsRulesForList=()=>PV_RULE_COLUMNS.some(pvLayoutOn);
// 17/12/2026: na consulta o filtro do Chamado vai só com as marcadas (pvBody) e o servidor lê os chamados.
const pvNeedsChamadosForList=()=>!pvConsulta()&&pvLayoutOn('chamado');
// Quando o que a tela precisa do DaVinci chega: a lista que esperava sai, e a tela mostra.
function pvDepsArrived(){if(!pvOnList())return;loadStoreSales();pvRender();}

// ─── Ordem da lista ──────────────────────────────────────────────────────────────────────────────
// 08/12/2026 (Marco, ao lado da lista do Controle de Estoque, que começa no pedido mais antigo: "qual a ordem
// utilizada, como podemos chegar num comum"): a lista abre como sempre (a compra mais recente primeiro) e o
// clique no cabeçalho da Data inverte (a mais antiga primeiro); o do Número ordena pelo número do pedido no
// sistema (o menor primeiro, como lá; outro clique inverte). Quem ordena é o servidor (`ordem`), antes de
// cortar a página: o Excel e as etiquetas dos marcados saem na mesma ordem. Como os filtros, a escolha não
// fica guardada: zera ao recarregar.
// M-786: a coluna Número saiu da tela, e com ela o clique que ordenava por ele (o servidor segue aceitando).
const PV_ORDEM_PADRAO='data_desc',PV_ORDENS={data:['desc','asc'],qtd:['desc','asc']};
const PV_ORDEM_TEXTO={data_desc:'a compra mais recente primeiro',data_asc:'a compra mais antiga primeiro',qtd_desc:'a maior quantidade primeiro',qtd_asc:'a menor quantidade primeiro'};
let pvOrdem=PV_ORDEM_PADRAO;
// A coluna clicada entra no 1º sentido dela; a que já ordena troca de sentido. Volta à 1ª página.
function pvOrdenar(col){
 const dirs=PV_ORDENS[col];if(!dirs)return;
 const [atual,sentido]=pvOrdem.split('_');
 pvOrdem=`${col}_${atual===col&&sentido===dirs[0]?dirs[1]:dirs[0]}`;
 pvChanged();
}
const pvOrdemDe=key=>{const [col,sentido]=pvOrdem.split('_');return col===key?sentido:'';};
// O cabeçalho de uma coluna que ordena: o nome vira o clique e a seta diz o sentido de agora.
function pvCabecalho(c){
 const dirs=PV_ORDENS[c.key];if(!dirs)return esc(c.head);
 const sentido=pvOrdemDe(c.key),outro=sentido===dirs[0]?dirs[1]:dirs[0];
 const dica=sentido?`Na ordem: ${PV_ORDEM_TEXTO[pvOrdem]}. Clique para ver ${PV_ORDEM_TEXTO[`${c.key}_${outro}`]}.`:`Clique para ordenar: ${PV_ORDEM_TEXTO[`${c.key}_${dirs[0]}`]}.`;
 return `<button type="button" class="pv-link pv-ordenar" data-pv-ordenar="${c.key}" title="${esc(dica)}">${esc(c.head)}${sentido?(sentido==='asc'?PV_SETA_CIMA:PV_SETA_BAIXO):''}</button>`;
}

// M-785: o filtro Plataforma da barra (guarda as marcadas) e o "Filtrar" da coluna Plataforma no Layout (guarda as
// desmarcadas) valem juntos: vão as plataformas que passam nos dois. null = nenhum dos dois ligado (sem filtro).
function pvPlataformasDoFiltro(){
 const barra=pvBarOn('plataforma'),layout=pvLayoutOn('plataforma');
 if(!barra&&!layout)return null;
 const doLayout=layout?new Set(pvLayoutChecked('plataforma')):null;
 return (barra?[...pvPlataformas]:pvOptions('plataforma').map(([v])=>v)).filter(v=>!doLayout||doLayout.has(v));
}

// ─── Leitura da lista ────────────────────────────────────────────────────────────────────────────
// O corpo do contrato §7.1 só com os filtros ligados (o resto ausente = sem filtro). M-913: e, com `contar`, o que as
// caixas abertas do Layout precisam que o ERP conte.
function pvBody({contar=true}={}){
 pvSituacaoDoArmazem();
 const b={},q=String(storeSalesQuery||'').trim().slice(0,PV_QUERY_MAX);if(q)b.q=q;
 const plataformas=pvPlataformasDoFiltro();if(plataformas)b.plataformas=plataformas;
 if(pvBarOn('conta'))b.contas=[...pvContas].map(k=>{const i=k.indexOf('|');return {channel:k.slice(0,i),store_id:k.slice(i+1)};});
 if(pvBarOn('equipe'))b.equipes=[...pvEquipes];
 const soLogistica=pvLogisticaNumeros(),doFlex=pvFlexNumeros(),doEnvio=pvEnvioFiltro(),noFlex=doFlex&&new Set(doFlex);
 // Logística e grupos do Flex marcados juntos: só os pedidos que estão nos dois.
 const daLogistica=soLogistica&&doFlex?soLogistica.filter(n=>noFlex.has(n)):soLogistica||doFlex;
 // Logística e Envio marcados: só os pedidos da Logística que passam no Envio.
 if(daLogistica&&doEnvio){const s=new Set(doEnvio.numeros||doEnvio.fora);b.numeros=daLogistica.filter(n=>doEnvio.numeros?s.has(n):!s.has(n));}
 else if(daLogistica)b.numeros=daLogistica;
 else if(doEnvio?.numeros)b.numeros=doEnvio.numeros;
 else if(doEnvio?.fora)b.numeros_fora=doEnvio.fora;
 if(!daLogistica&&pvBarOn('situacao'))b.situacoes=[...pvBarChecked('situacao')].map(v=>v==='sem'?'sem':Number(v));
 // 11/12/2026: a aba travada do armazém (o /me dela trouxe colunas.pedidos.situacoes) pede sempre as situações dela —
 // com nada marcado no menu (ou as três), as três. O servidor já cerca a lista nelas; mas quem é liberado no cadastro
 // com a aba aberta deixa de ser cercado na hora, e a aba, que só relê o /me no F5, enchia de pedidos de todas as
 // situações na releitura de cada minuto. Assim a aba velha nunca mostra mais do que o menu Situação dela.
 else{const doArmazem=pvConsulta()?pvDoGrupo().situacoes:null;if(doArmazem)b.situacoes=[...doArmazem];}
 if(pvDataDe)b.data_de=pvDataDe;
 if(pvDataAte)b.data_ate=pvDataAte;
 if(pvPorEnvio())b.data_por='envio';
 if(pvLayoutOn('produtos_categoria'))b.categorias=pvLayoutChecked('produtos_categoria');
 if(pvLayoutOn('tag_envio'))b.tags=pvLayoutChecked('tag_envio');
 // M-817: a Etiqueta da barra (só para quem tem a coluna aberta: o botão só aparece para ela).
 if(pvColunaAberta('etiqueta')&&pvBarOn('etiqueta'))b.etiqueta=[...pvEtiquetas];
 const listas={};
 if(pvSkuPick.produtos.size)listas.produtos=[...pvSkuPick.produtos];
 if(pvSkuPick.sku.size)listas.sku=[...pvSkuPick.sku];
 if(pvLayoutOn('categoria_venda'))listas.categoria_venda=pvSkusByRule('categoria_venda',new Set(pvLayoutChecked('categoria_venda')));
 if(pvLayoutOn('centro_custo'))listas.centro_custo=pvSkusByRule('centro',new Set(pvLayoutChecked('centro_custo')));
 if(pvLayoutOn('produtos_condicoes'))listas.condicoes=pvSkusByRule('condicoes',new Set(pvLayoutChecked('produtos_condicoes')));
 if(Object.keys(listas).length)b.listas_skus=listas;
 if(pvLayoutOn('chamado'))b.chamado=pvConsulta()?{marcados:pvLayoutChecked('chamado')}:pvChamadoFiltro();
 // M-912: grupos null = todas marcadas (só De e Até filtram).
 if(pvLayoutOn('total'))b.total=pvTotalFiltro();
 if(pvLayoutOn('previsao_entrega'))b.previsao={grupos:pvOff.previsao_entrega.size?pvLayoutChecked('previsao_entrega'):null,de:pvPrevisao.de||null,ate:pvPrevisao.ate||null};
 pvTodosNoCorpo(b,contar); // M-913
 if(pvOrdem!==PV_ORDEM_PADRAO)b.ordem=pvOrdem;
 if(typeof pvCorteNoCorpo==='function')pvCorteNoCorpo(b); // M-817: o filtro Corte ligado (pedidos2-corte.js)
 // 16/12/2026: quem só consulta pede as regras do produto junto com a lista, só com alguma das três à vista.
 if(pvConsulta()&&PV_RULE_COLUMNS.some(pvShown))b.regras=true;
 return b;
}
// 11/12/2026, Data > "Dia do envio": o dia do envio mora no DaVinci, não no ERP. Quem só consulta manda `data_por` e
// as datas para a rota dele, que faz a troca no servidor. Quem lê direto no ERP (o administrador) pede aqui os números
// dos pedidos enviados no período, logo antes de cada leitura da lista e do Excel, e manda `enviados` no lugar das
// datas (o ERP recusa `data_por`: um período do envio nunca é lido como dia da compra). Nada fica guardado: cada
// leitura pede de novo. `semLer` (o Excel dos marcados, onde os filtros não contam): só tira as três chaves.
const PV_ENVIADOS_ROTA='/api/pedidos-venda/enviados',PV_ENVIADOS_ERRO='Não foi possível ler os pedidos enviados no período agora.';
async function pvEnvioResolver(body,{semLer=false}={}){
 if(body.data_por!=='envio')return body;
 const {data_por,data_de,data_ate,...resto}=body;
 if(semLer)return resto;
 let r,d=null;
 try{r=await pvConsultaPost({de:data_de||null,ate:data_ate||null},PV_ENVIADOS_ROTA);d=await r.json().catch(()=>null);}catch(_){throw new Error(PV_ENVIADOS_ERRO);}
 // A recusa do período (mais de 180 dias, data ruim) diz o que fazer: vale a frase do servidor.
 if(r.status===422&&typeof d?.detail?.message==='string'&&d.detail.message)throw new Error(d.detail.message);
 if(!r.ok||!d||!Array.isArray(d.numeros))throw new Error(PV_ENVIADOS_ERRO);
 return {...resto,enviados:d.numeros.map(String)};
}
// loading = pedido ao ERP no caminho; waiting = esperando o DaVinci (regras ou chamados) para montar o corpo.
// totalDe = o filtro Total da lista que está na tela (M-912: a nota "N pedidos com Total…" é só dela).
// semContar = a chave do mesmo pedido (`de`) sem o que só conta para as caixas abertas (M-913).
let pvLoad={key:null,seq:0,loading:false,waiting:false,error:'',data:null,totalDe:'null',semContar:{de:'',chave:''}};
const pvKeyOf=body=>JSON.stringify(body)+'|'+(stateAt?stateAt.getTime():0);
// A lista é lida de novo quando muda o pedido (busca, filtros, página) ou o state (o Atualizar e o de
// cada minuto); enquanto a nova não chega, a de antes fica na tela. Chamado por app.js (refresh) e
// navigation.js como antes.
async function loadStoreSales(){
 // Uma lista posta por fora (product-stock.js, o "V 310306" do estoque) fica como veio.
 if(storeSales&&storeSales!==pvLoad.data){pvLoad={...pvLoad,data:storeSales,seq:pvLoad.seq+1,loading:false,error:'',key:pvKeyOf({...pvBody(),offset:storeSalesOffset})};pvTakeOpcoes(storeSales);return;}
 // Os filtros que dependem do DaVinci esperam a leitura dele (a de agora: o state mudou, ela é refeita;
 // a lista de produtos igual não pede as regras de novo).
 if(pvNeedsRulesForList()){
  if(pvRules.from!==(pvConsulta()?'consulta':state))pvRulesEnsure();
  if(pvRules.state==='erro'){pvLoad={...pvLoad,waiting:false,error:'Não foi possível ler o centro de custo e as condições agora.',key:'regras'};return;}
  if(pvRules.state!=='ok'){pvLoad.waiting=true;return;}
 }
 if(pvNeedsChamadosForList()){
  if(pvChamados.from!==stateAt)pvChamadosEnsure();
  if(pvChamados.state==='erro'){pvLoad={...pvLoad,waiting:false,error:'Não foi possível ler os chamados agora.',key:'chamados'};return;}
  if(pvChamados.state!=='ok'){pvLoad.waiting=true;return;}
 }
 if(pvLogistica.size||pvEnvio.size){
  if(pvUrg.from!==stateAt)pvUrgEnsure();
  if(pvUrg.state==='erro'){pvLoad={...pvLoad,waiting:false,error:'Não foi possível ler os pedidos da Logística agora.',key:'urgentes'};return;}
  if(pvUrg.lendo||pvUrg.state!=='ok'){pvLoad.waiting=true;return;}
  // Um grupo que o DaVinci deixou de mandar sai das marcadas.
  for(const k of [...pvLogistica])if(!pvUrg.grupos.some(g=>g.chave===k))pvLogistica.delete(k);
  // Uma opção que o DaVinci deixou de mandar (o Flex para quem não o vê mais) sai das marcadas.
  for(const k of [...pvEnvio])if(!pvUrg.envio?.opcoes.some(o=>o.chave===k))pvEnvio.delete(k);
 }
 if(pvFlexGrupos.size){
  // Quem deixou de ver o Flex perde as marcadas; os outros esperam a leitura dos casos.
  if(!pvFlexVe())pvFlexGrupos=new Set();
  else{
   pvFlexEnsure();
   if(!fpLido&&fpErro){pvLoad={...pvLoad,waiting:false,error:'Não foi possível ler os pedidos Flex agora.',key:'flex'};return;}
   if(!fpLido){pvLoad.waiting=true;return;}
  }
 }
 // M-913: Reembolso, vídeos, Devolução e Status na plataforma ligados esperam os números da lista inteira.
 const falta=pvTodosFalta();
 if(falta==='espera'){pvLoad.waiting=true;return;}
 if(falta){pvLoad={...pvLoad,waiting:false,...falta};return;}
 // M-817: com o filtro Corte ligado, a lista espera a leitura do Corte (pedidos2-corte.js).
 if(typeof pvCorteEspera==='function'){const p=pvCorteEspera();if(p==='erro'){pvLoad={...pvLoad,waiting:false,error:PV_CORTE_ERRO,key:'corte'};return;}if(p){pvLoad.waiting=true;return;}}
 pvLoad.waiting=false;
 let body={...pvBody(),offset:storeSalesOffset,limit:PV_PAGE},key=pvKeyOf({...body,limit:undefined});
 // 01/12/2026: a lista pedida ANTES do primeiro estado (junto com ele, para a tela abrir mais cedo) vale
 // para esse estado: com os mesmos filtros, não é pedida de novo quando ele chega.
 if(stateAt&&!pvLoad.error&&pvLoad.key===JSON.stringify({...body,limit:undefined})+'|0')pvLoad.key=key;
 if((key===pvLoad.key||pvLoad.semContar.de===pvLoad.key&&key===pvLoad.semContar.chave)&&(pvLoad.loading||pvLoad.error||storeSales))return;
 // M-257 (02/12/2026): com um atalho da Data marcado, cada leitura refaz De e Até antes (o dia pode ter
 // virado); se mudaram, a lista volta à 1ª página. Data digitada não muda sozinha.
 if(pvDataAtalhoRefaz()){body={...pvBody(),offset:storeSalesOffset,limit:PV_PAGE};key=pvKeyOf({...body,limit:undefined});}
 const seq=++pvLoad.seq;pvLoad.key=key;pvLoad.semContar={de:key,chave:pvKeyOf({...pvSemContar(body),limit:undefined})};pvLoad.loading=true;pvLoad.error='';
 let d=null,error='';
 try{
  // Dia do envio (só quem lê direto no ERP): primeiro os números do período; se essa leitura falhar, a lista NÃO é
  // pedida (nunca cai para o dia da compra). A chave acima é a do corpo com as datas, sem os números.
  const consulta=pvConsulta(),pronto=consulta||body.data_por!=='envio'?body:await pvEnvioResolver(body);
  if(seq!==pvLoad.seq)return;
  const r=consulta?await pvConsultaPost(pronto):await storePost('/api/erp-local/store-sales/lista',pronto);d=await r.json().catch(()=>null);
  if(!r.ok||!d||!Array.isArray(d.items))throw new Error(consulta?pvConsultaErro(r,d):pvReplyText(d,'Não foi possível ler os pedidos agora.'));
 }catch(e){error=e?.message||'Não foi possível ler os pedidos agora.';d=null;}
 if(seq!==pvLoad.seq)return;
 pvLoad.loading=false;pvLoad.error=error;
 if(d){
  storeSales=d;pvLoad.data=d;pvLoad.totalDe=JSON.stringify(body.total||null);pvTakeOpcoes(d);
  // A lista encolheu e a página passou do fim: a última que existe.
  const total=Number(d.total||0);if(total>0&&storeSalesOffset>=total){storeSalesOffset=Math.floor((total-1)/PV_PAGE)*PV_PAGE;pvLoad.key=null;loadStoreSales();}
 }
 if(pvOnList())pvRender();
}
// A lista de quem só consulta: a rota do DaVinci, com a sessão da pessoa.
const pvConsultaPost=(body,rota=PV_CONSULTA_ROTA)=>fetch(rota,{method:'POST',credentials:'same-origin',headers:{'Content-Type':'application/json',Accept:'application/json'},body:JSON.stringify(body)});
function pvConsultaErro(r,d){
 const det=d?.detail;
 if(r.status===401)return 'Sua sessão terminou. Entre de novo no DaVinci.';
 if(r.status===403)return det?.code==='no_stock_tag'?'Você não tem tag de estoque: peça a um administrador.':'Você não tem acesso aos pedidos.';
 return det&&typeof det==='object'&&typeof det.message==='string'&&det.message||'Não foi possível ler os pedidos agora.';
}
// Lê de novo a lista e o que o DaVinci guarda dos pedidos da página (o Atualizar e a releitura de cada minuto).
// 10/12/2026 (revisão): o Atualizar também lê de novo o Status/Envio e o Chamado da página; 15/12/2026, o Reembolso.
function pvConsultaReler(desenhar=false){pvLoad={...pvLoad,key:null,error:''};pvRules={...pvRules,from:null};pvExp={...pvExp,key:''};pvStatus={...pvStatus,key:''};pvReemb={...pvReemb,key:''};pvChamados={...pvChamados,from:''};if(typeof pvCorteReler==='function')pvCorteReler();loadStoreSales();if(desenhar)pvRender();}
function pvRetry(){
 if(pvLoad.key==='regras')pvRulesEnsure({force:true});
 if(pvLoad.key==='chamados')pvChamadosEnsure({force:true});
 if(pvLoad.key==='urgentes'||pvLoad.key==='status')pvUrgEnsure({force:true});
 for(const tipo of Object.keys(PV_TODOS))if(pvLoad.key===`todos|${tipo}`)pvTodosEnsure(tipo,{force:true}); // M-913
 if(pvLoad.key==='corte'&&typeof pvCorteEnsure==='function')pvCorteEnsure({force:true});
 pvLoad={...pvLoad,key:null,error:''};loadStoreSales();pvRender();
}
// Filtro, busca ou página mudou: a 1ª página (menos na página), sem perder os marcados.
function pvChanged({keepPage=false}={}){if(!keepPage)storeSalesOffset=0;loadStoreSales();pvRender();}

// ─── Barra ───────────────────────────────────────────────────────────────────────────────────────
let pvMenu='',pvContaBusca='',pvLayoutOpen=new Set(),pvExcelBusy=false;
const pvBox=(attr,key,v,t,checked,dica='')=>`<label${dica?pvTip(dica):''}><input type="checkbox" ${attr}="${key}" value="${esc(v)}" ${checked?'checked':''}>${esc(t)}</label>`;
function pvContaOptions(){const q=pvNorm(pvContaBusca.trim()),all=pvOptions('conta');return q?all.filter(([,nome])=>pvNorm(nome).includes(q)):all;}
function pvFilterMenu(key){
 // Envio: só para quem recebe os pedidos Flex do DaVinci. 17/12/2026: quem só consulta (a coluna Envio aberta no grupo:
 // pvBar) tem o botão sempre; os modos são lidos quando o menu abre (storeSalesPage) e chegam na cerca dela.
 if(key==='envio'&&!pvConsulta()&&!pvUrg.envio&&!pvEnvio.size)return '';
 // Situação sem efeito enquanto a Logística está marcada: sem o destaque e sem a contagem.
 // Com um grupo do Flex marcado (03/12/2026) quem filtra é ele: o botão diz "Situação (Flex N)".
 const doFlex=key==='situacao'&&pvFlexGrupos.size>0;
 const semEfeito=key==='situacao'&&pvLogistica.size>0&&!doFlex;
 const open=pvMenu===key,checked=pvBarChecked(key),on=doFlex||pvBarOn(key)&&!semEfeito,name=pvBarNames[key];
 let body='',search='',nota='';
 if(open&&key==='conta'){
  search=`<label class="lst-menu-search">${catalogBarIcons.search}<input data-pv-contas-q data-pv-focus="contas-q" value="${esc(pvContaBusca)}" placeholder="Buscar conta..." aria-label="Buscar conta" autocomplete="off"></label>`;
  let group='';
  for(const [v,nome,plat] of pvContaOptions()){if(plat!==group){group=plat;body+=`<div class="pv-menu-grupo">${esc(plat)}</div>`;}body+=pvBox('data-pv-option',key,v,nome,checked.has(v));}
  if(!body)body=`<p class="catalog-bar-note">${pvContaBusca.trim()?'Nenhuma conta encontrada.':'Nenhuma conta.'}</p>`;
 }else if(open&&key==='envio'){
  body=pvOptions(key).map(([v,t,dica])=>`<label title="${esc(dica)}"><input type="checkbox" data-pv-option="envio" value="${esc(v)}" ${checked.has(v)?'checked':''}>${esc(t)}</label>`).join('');
  if(!body)body=`<p class="catalog-bar-note">${pvUrg.state==='erro'||pvUrg.state==='ok'?'Não foi possível ler agora.':'Carregando…'}</p>`;
  nota=`<p class="catalog-bar-note pv-log-nota">${PV_ENVIO_NOTA}</p>`;
 }else if(open){
  body=pvOptions(key).map(([v,t])=>pvBox('data-pv-option',key,v,t,checked.has(v))).join('');
  if(key==='situacao'&&pvFlexVe()){
   // Os grupos do Flex, separados por um título, só para quem vê o Flex. Os casos são lidos ao abrir o menu.
   const flex=pvFlexOpcoes();
   body+=`<div class="pv-menu-grupo pv-menu-grupo-flex" data-pv-flex-titulo>Flex</div>${flex.length?`${flex.map(o=>`<label title="${esc(o.dica)}"><input type="checkbox" data-pv-option="flex_grupo" value="${o.chave}" ${pvFlexGrupos.has(o.chave)?'checked':''}>${esc(`${o.nome} (${qty(o.numeros.length)})`)}</label>`).join('')}<p class="catalog-bar-note pv-flex-nota">${PV_FLEX_NOTA}</p>`:`<p class="catalog-bar-note pv-flex-nota" data-pv-flex-espera>${fpErro?'Não foi possível ler os pedidos Flex agora.':'Carregando…'}</p>`}`;
  }
  if(semEfeito)nota=`<p class="catalog-bar-note pv-log-nota">${PV_SITUACAO_SEM_EFEITO}</p>`;
 }
 const menu=open?`<div class="catalog-bar-menu lst-menu pv-menu" data-pv-menu-box="${key}" role="group" aria-label="${name}">${search}<div class="catalog-bar-menu-head"><button type="button" data-pv-all="${key}">Marcar todas</button><span aria-hidden="true">·</span><button type="button" data-pv-none="${key}">Limpar</button></div><div class="catalog-bar-options">${body}</div>${nota}</div>`:'';
 const title=semEfeito?` title="${esc(PV_SITUACAO_SEM_EFEITO)}"`:key==='envio'?' title="Como o pedido sai: Flex, Agência, Envio próprio ou Correios"':'';
 return `<div class="catalog-bar-filter" data-pv-menu-wrap><button type="button" class="catalog-bar-button${on?' is-filtered':''}" data-pv-menu="${key}" aria-haspopup="true" aria-expanded="${open}"${title}>${esc(doFlex?`${name} (Flex ${pvFlexGrupos.size})`:on?`${name} (${checked.size})`:name)}${catalogBarIcons.down}</button>${menu}</div>`;
}
// M-257 (02/12/2026): Limpar; os atalhos Hoje, Últimos 7 dias e Últimos 30 dias (periodoCaixinhas e
// periodoDoAtalho, do app.js); o traço; De e Até. O botão segue ligado só por De ou Até preenchido.
// 11/12/2026: entre o Limpar e os atalhos, o dia que a Data filtra (Dia da compra | Dia do envio); atalhos, De e Até
// valem para os dois. No dia do envio o botão diz "Data do envio" (o Limpar não muda a escolha).
function pvDataMenu(){
 const open=pvMenu==='data',on=!!(pvDataDe||pvDataAte),envio=pvDataPor==='envio';
 const por=(k,label,dica)=>`<label title="${dica}"><input type="radio" name="pv-data-por" data-pv-data-por="${k}"${pvDataPor===k?' checked':''}>${label}</label>`;
 const dias=`<div class="catalog-bar-options pv-data-por" role="radiogroup" aria-label="Dia que a Data filtra">${por('compra','Dia da compra','O dia em que a venda foi feita')}${por('envio','Dia do envio','O dia em que o pedido saiu, como no Controle de Estoque')}</div>`;
 const line=(k,label,value)=>`<label class="pv-data-linha"><span>${label}</span><input type="date" data-pv-data="${k}" data-pv-focus="data-${k}" value="${esc(value)}" aria-label="Data ${label==='De'?'de':'até'}"></label>`;
 const menu=open?`<div class="catalog-bar-menu lst-menu pv-menu pv-menu-data" data-pv-menu-box="data" role="group" aria-label="Data"><div class="catalog-bar-menu-head"><button type="button" data-pv-data-clear>Limpar</button></div>${dias}<div class="catalog-bar-options pv-data-atalhos">${periodoCaixinhas('data-pv-data-atalho',pvDataAtalho)}</div><div class="pv-data">${line('de','De',pvDataDe)}${line('ate','Até',pvDataAte)}</div></div>`:'';
 return `<div class="catalog-bar-filter" data-pv-menu-wrap><button type="button" class="catalog-bar-button${on?' is-filtered':''}" data-pv-menu="data" aria-haspopup="true" aria-expanded="${open}" title="${envio?'Dia do envio: o dia em que o pedido saiu':'Dia da venda'}">${envio?'Data do envio':'Data'}${catalogBarIcons.down}</button>${menu}</div>`;
}
// M-257: De e Até de novo pelo atalho marcado (hoje em Brasília); true se mudaram (e a lista volta à 1ª página).
function pvDataAtalhoRefaz(){
 const p=pvDataAtalho?periodoDoAtalho(pvDataAtalho):null;
 if(!p||p.de===pvDataDe&&p.ate===pvDataAte)return false;
 pvDataDe=p.de;pvDataAte=p.ate;storeSalesOffset=0;return true;
}
// Produtos e SKU (M-177 item 5): busca no cadastro por nome ou código; até 150 caixinhas; sem busca,
// só as marcadas.
// 17/12/2026: quem só consulta busca no catálogo dos pedidos da cerca (pvCatalog) e, com o Código fechado pelo grupo,
// só pelo nome (o código não aparece na caixa); com a Descrição fechada o nome já vem vazio do servidor.
const pvSkuPorCodigo=()=>pvColunaAberta('sku');
function pvSkuOptions(key){
 const q=pvNorm(pvSkuQuery[key].trim()),picked=pvSkuPick[key];
 if(!q){const out=[...picked].map(sku=>({sku,name:(pvConsulta()?pvCatalog():state?.products||[]).find(p=>p.sku===sku)?.name||''}));return {items:out.sort((a,b)=>pvAZ(a.sku,b.sku)),total:out.length};}
 const porCodigo=pvSkuPorCodigo();
 const hits=pvCatalog().filter(p=>porCodigo&&pvNorm(p.sku).includes(q)||pvNorm(p.name).includes(q)).map(p=>({sku:String(p.sku),name:String(p.name||'')}));
 hits.sort((a,b)=>key==='sku'?pvAZ(a.sku,b.sku):pvAZ(a.name||a.sku,b.name||b.sku));
 return {items:hits.slice(0,PV_SKU_MAX),total:hits.length};
}
// M-912: a nota do Filtrar do Total. N é o total da lista que está na tela, sem o pedido achado só pelo número (fora dos
// filtros); enquanto a do valor novo não chega, "Carregando…".
function pvTotalNota(){
 if(!pvTotal.texto.trim())return '';
 const f=pvTotalFiltro();if(!f)return PV_TOTAL_NOTA;
 if(pvLoad.totalDe!==JSON.stringify(f))return pvLoad.error?'':'Carregando…';
 return `${plural(Math.max(0,Number(storeSales?.total||0)-Number(storeSales?.fora_do_filtro||0)),'pedido','pedidos')} com Total ${PV_TOTAL_OPS.find(([v])=>v===f.op)[1].toLowerCase()} R$ ${pvMoney(f.valor)}.`;
}
// M-912: De e Até da Previsão de entrega, como os da Data da barra.
function pvPrevisaoDatas(){
 const linha=(k,label)=>`<label class="pv-data-linha"><span>${label}</span><input type="date" data-pv-previsao="${k}" data-pv-focus="previsao-${k}" value="${esc(pvPrevisao[k])}" aria-label="Previsão de entrega ${label==='De'?'de':'até'}"></label>`;
 return `<div class="pv-data">${linha('de','De')}${linha('ate','Até')}</div>`;
}
function pvLayoutBox(key){
 const label=pvColumns.find(c=>c.key===key).label;
 let body;
 if(PV_LAYOUT_SKUS.includes(key)){
  const {items,total}=pvSkuOptions(key),q=pvSkuQuery[key].trim(),picked=pvSkuPick[key],codigo=pvSkuPorCodigo();
  const opts=items.map(i=>`<label class="pv-sku-opcao"><input type="checkbox" data-pv-skuopt="${key}" value="${esc(i.sku)}" ${picked.has(i.sku)?'checked':''}><span class="pv-sku-textos">${key==='sku'?`<span class="pv-mono">${esc(i.sku)}</span><small>${esc(i.name||pvDash)}</small>`:codigo?`<span>${esc(i.name||i.sku)}</span><small class="pv-mono">${esc(i.sku)}</small>`:`<span>${esc(i.name||pvDash)}</span>`}</span></label>`).join('');
  // 17/12/2026: quem só consulta espera o catálogo (pvCatalogoEnsure); sem ele, a caixa avisa e não diz "Nada encontrado".
  const semCatalogo=pvConsulta()&&!pvRules.catalogo?pvRules.catalogoErro?'Não foi possível ler agora.':q?'Carregando…':'':'';
  const note=semCatalogo||(!items.length?(q?'Nada encontrado.':'Digite para buscar.'):total>items.length?`Mostrando ${qty(items.length)} de ${qty(total)}; continue digitando.`:'');
  body=`<label class="lst-menu-search pv-sku-busca">${catalogBarIcons.search}<input data-pv-skuq="${key}" data-pv-focus="skuq-${key}" value="${esc(pvSkuQuery[key])}" placeholder="${key==='sku'?'Código ou nome do produto...':'Nome ou código do produto...'}" aria-label="${key==='sku'?'Código ou nome do produto':'Nome ou código do produto'}" autocomplete="off"></label><div class="catalog-bar-menu-head"><button type="button" data-pv-lall="${key}">Marcar todas</button><span aria-hidden="true">·</span><button type="button" data-pv-lnone="${key}">Limpar</button></div><div class="p2-layout-values">${opts}${note?`<p class="catalog-bar-note">${esc(note)}</p>`:''}</div>`;
 }else if(key==='logistica'){
  // 03/12/2026: as mesmas caixinhas do filtro que ficava na barra: um grupo por linha com quantos pedidos
  // tem, a explicação na dica, o grave (Problemas sem chamado) em vermelho enquanto tiver pedido, e a nota.
  const opts=pvUrg.grupos.map(g=>`<label title="${esc(g.dica)}"${g.grave&&g.pedidos?' class="pv-log-grave"':''}><input type="checkbox" data-pv-lvalue="logistica" value="${esc(g.chave)}" ${pvLogistica.has(g.chave)?'checked':''}>${esc(`${g.nome} (${qty(g.pedidos)})`)}</label>`).join('');
  const note=opts?'':pvUrg.state==='erro'?'Não foi possível ler agora.':'Carregando…';
  body=`<div class="catalog-bar-menu-head"><button type="button" data-pv-lall="${key}">Marcar todas</button><span aria-hidden="true">·</span><button type="button" data-pv-lnone="${key}">Limpar</button></div><div class="p2-layout-values">${note?`<p class="catalog-bar-note">${note}</p>`:''}${opts}</div><p class="catalog-bar-note pv-log-nota">${PV_LOGISTICA_NOTA}</p>`;
 }else if(key==='total'){
  // M-912: as bolinhas, o valor e a nota: quantos pedidos a lista tem ou, se não se lê o valor, como escrever.
  const opts=PV_TOTAL_OPS.map(([v,t])=>`<label><input type="radio" name="pv-total-op" data-pv-total-op="${v}"${pvTotal.op===v?' checked':''}>${t}</label>`).join('');
  const nota=pvTotalNota();
  body=`<div class="catalog-bar-menu-head"><button type="button" data-pv-lnone="total">Limpar</button></div><div class="p2-layout-values" role="radiogroup" aria-label="Comparar o Total">${opts}</div><label class="pv-data-linha pv-total-valor"><span>R$</span><input type="text" inputmode="decimal" data-pv-total-valor data-pv-focus="total-valor" value="${esc(pvTotal.texto)}" maxlength="20" placeholder="1.000,00" aria-label="Valor do Total em reais" autocomplete="off"></label>${nota?`<p class="catalog-bar-note pv-log-nota" data-pv-total-nota>${esc(nota)}</p>`:''}`;
 }else{
  const off=pvOff[key],options=pvOptions(key);
  const waiting=PV_RULE_COLUMNS.includes(key)?pvRules.state==='loading'&&!Object.keys(pvRules.produtos).length?'Carregando…':pvRules.state==='erro'?'Não foi possível ler agora.':'':key==='chamado'?pvConsulta()?'':pvChamados.state==='loading'?'Carregando…':pvChamados.state==='erro'?'Não foi possível ler agora.':'':key==='previsao_entrega'&&!storeSales?.contagens?.previsao?pvLoad.error?'Não foi possível ler agora.':'Carregando…':key==='status'||PV_SIM_NAO.includes(key)?pvTodosNota(key):'';
  body=`<div class="catalog-bar-menu-head"><button type="button" data-pv-lall="${key}">Marcar todas</button><span aria-hidden="true">·</span><button type="button" data-pv-lnone="${key}">Limpar</button></div><div class="p2-layout-values">${waiting?`<p class="catalog-bar-note">${waiting}</p>`:''}${options.map(([v,t,dica])=>pvBox('data-pv-lvalue',key,v,t,!off.has(v),dica)).join('')}</div>${key==='previsao_entrega'?pvPrevisaoDatas():''}`;
 }
 return `<div class="p2-layout-filter" data-pv-layout-box="${key}" role="group" aria-label="Filtrar ${esc(label)}">${body}</div>`;
}
// 17/12/2026 (Eduardo: "se marcar que e para ver e para ver", "não pode ter uma trava"): o grupo que tira o Layout
// tira o arrumar das colunas (mostrar, esconder, a ordem), nunca o Filtrar das colunas que ele deixa abertas. Sem o
// Layout, no lugar do botão vem "Filtros": só as colunas abertas que filtram, nos mesmos grupos e com as mesmas caixas,
// sem caixinha de mostrar, sem alça e sem Marcar todas/Limpar das colunas. Nenhuma coluna aberta filtra: nada.
const pvFiltra=key=>PV_FILTERABLE.has(key)&&(!pvConsulta()||PV_CONSULTA_FILTRA.has(key));
function pvLayoutMenu(){
 const soFiltros=pvSemLayout(),qual=soFiltros?'filtros':'layout',open=pvMenu===qual;
 if(soFiltros&&!pvLayoutColumns().some(c=>pvFiltra(c.key)))return '';
 const dica=key=>key==='logistica'?pvTip(PV_LOGISTICA_DICA):key==='localizacao'?pvTip(PV_LOCALIZACAO_DICA):key==='reembolso'?pvTip(PV_REEMBOLSO_DICA):'';
 const row=c=>{
  const filter=pvFiltra(c.key),on=filter&&pvLayoutOn(c.key),expanded=filter&&pvLayoutOpen.has(c.key);
  const link=filter?`<button type="button" class="p2-layout-link${on?' is-on':''}" data-pv-layout-filter="${c.key}" aria-expanded="${expanded}" aria-label="${on?'Filtro ligado':'Filtrar'}: ${esc(c.label)}">${on?'Filtro ligado':'Filtrar'}</button>`:'';
  const nome=soFiltros?`<span class="pv-filtros-nome p2-layout-sub"${dica(c.key)}>${esc(c.label)}</span>`:`${ordemAlca(PV_ORDEM,c.key)}<label class="p2-layout-sub"${dica(c.key)}><input type="checkbox" data-pv-column="${c.key}" ${pvShown(c.key)?'checked':''}>${esc(c.label)}</label>`;
  return `<div class="p2-layout-row" data-pv-layout-row="${c.key}">${nome}${link}</div>${expanded?pvLayoutBox(c.key):''}`;
 };
 // M-786: um grupo por vez, igual ao Estoque: a linha-título com a caixinha que marca ou desmarca todas as colunas do
 // grupo (marcada quando todas estão), as colunas recuadas embaixo e um traço fino entre os grupos. Cada grupo tem a
 // sua lista: a alça só leva a coluna para outro lugar do mesmo grupo. Grupo sem coluna aberta para a pessoa não aparece.
 const colunas=open?pvLayoutColumns().filter(c=>!soFiltros||pvFiltra(c.key)):[];
 const grupos=PV_GRUPOS.map(g=>{
  const dele=colunas.filter(c=>c.grupo===g.id);if(!dele.length)return '';
  const titulo=soFiltros?`<span class="pv-filtros-nome">${esc(g.nome)}</span>`:`<label title="Marcar ou desmarcar todas as colunas de ${esc(g.nome)}"><input type="checkbox" data-pv-grupo="${g.id}" ${dele.every(c=>pvShown(c.key))?'checked':''}>${esc(g.nome)}</label>`;
  return `<div class="pv-layout-grupo" data-pv-layout-grupo="${g.id}" role="group" aria-label="${esc(g.nome)}"><div class="p2-layout-row pv-layout-titulo">${titulo}</div>${dele.map(row).join('')}</div>`;
 }).join('');
 const cabeca=soFiltros?'':`<div class="catalog-bar-menu-head"><button type="button" data-pv-layout-all>Marcar todas</button><span aria-hidden="true">·</span><button type="button" data-pv-layout-none>Limpar</button>${ordemOriginal(PV_ORDEM)}</div>`;
 const nome=soFiltros?'Filtros':'Layout';
 const menu=open?`<div class="catalog-bar-menu p2-layout-menu lst-menu pv-menu${soFiltros?' pv-so-filtros':''}" data-pv-menu-box="${qual}" role="group" aria-label="${nome}">${cabeca}<div class="p2-layout-options pv-layout-grupos">${grupos}</div></div>`:'';
 return `<div class="catalog-bar-filter" data-pv-menu-wrap><button type="button" class="catalog-bar-button${pvLayoutFiltered()?' is-filtered':''}" data-pv-menu="${qual}" aria-haspopup="true" aria-expanded="${open}" title="${soFiltros?'Filtrar a lista pelas colunas liberadas':'Escolher as colunas que a lista mostra'}">${nome}${catalogBarIcons.down}</button>${menu}</div>`;
}
function pvCount(){
 if(!storeSales)return pvLoad.error?plural(0,'pedido','pedidos'):'Carregando…';
 const n=pvPicks.size;
 if(!pvImprime())return plural(Number(storeSales.total||0),'pedido','pedidos'); // sem caixinha para marcar
 return `${plural(Number(storeSales.total||0),'pedido','pedidos')} · ${plural(n,'selecionado','selecionados')}${n?'<button type="button" data-pv-picks-clear aria-label="Limpar seleção" title="Limpar seleção">×</button>':''}`;
}
function pvBar(){
 // Quem só consulta: sem o Excel e, com uma equipe só, sem o filtro Equipes.
 // 17/12/2026 (Eduardo: "se marcar que e para ver e para ver", "não pode ter uma trava"): o Envio também para quem só
 // consulta, com a coluna Envio aberta no grupo dela (pvColunaAberta; para o administrador, sempre). Os pedidos de cada
 // modo vêm do DaVinci já na cerca dela (pedido_logistica._para_a_consulta).
 // M-817 (12/12/2026): depois de Situação/Envio e antes de Data, os filtros rápidos Corte (pedidos2-corte.js) e Etiqueta,
 // cada um só para quem tem a coluna aberta (no lugar dos botões "Liberados"/"Em previsão" de 11/12, que saíram).
 const consulta=pvConsulta();
 return `<form id="pv-bar" class="catalog-bar pv-bar" role="search" data-pv-bar><label class="catalog-bar-search">${catalogBarIcons.search}<input name="query" data-pv-focus="q" value="${esc(storeSalesQuery)}" maxlength="${PV_QUERY_MAX}" placeholder="Buscar por número ou nome..." aria-label="Buscar por número ou nome" title="Número do pedido na plataforma (aceita também o número antigo), cliente, conta, código ou produto" autocomplete="off"></label>${['plataforma','conta',...!consulta||pvOpcoes.equipes.length>1?['equipe']:[],'situacao',...pvColunaAberta('envio')?['envio']:[]].map(pvFilterMenu).join('')}${typeof pvCorteMenu==='function'?pvCorteMenu():''}${pvColunaAberta('etiqueta')?pvFilterMenu('etiqueta'):''}${pvDataMenu()}${pvLayoutMenu()}${consulta?'':`<button type="button" class="catalog-bar-button" data-pv-excel ${pvExcelBusy?'disabled':''} title="Baixar os marcados ou, sem marcados, a lista filtrada, nas colunas do Layout">${catalogBarIcons.download}Excel</button>`}${pvImprime()?pvEtiquetasBotoes():''}${pvReembolsoNaBarra()?'<button type="button" class="catalog-bar-button" data-pv-reembolso-incluir title="Incluir um reembolso pelo número do pedido">+ Reembolso</button>':''}<button type="button" class="catalog-bar-button catalog-bar-primary" data-pv-refresh title="${consulta?'Ler de novo os pedidos':'Ler de novo os pedidos e consultar as plataformas dos pedidos desta página'}">${catalogBarIcons.refresh}${!consulta&&pvAtualizando?'Atualizando…':'Atualizar'}</button><div class="catalog-bar-end"><span class="catalog-bar-count" data-pv-count>${pvCount()}</span></div></form>`;
}

// ─── Tabela ──────────────────────────────────────────────────────────────────────────────────────
// Os itens da venda (contrato §7.1); uma resposta sem eles (a lista antiga, posta por fora) usa os SKUs.
const pvItems=s=>Array.isArray(s.itens)?s.itens:(Array.isArray(s.skus)?s.skus:[]).map(sku=>({sku,nome:'',quantidade:'1',categoria:'',tag:'',kit:false,componentes:[]}));
const pvQtyNumber=q=>Number(String(q??'').replace(/\./g,'').replace(',','.'));
const pvTimes=i=>pvQtyNumber(i.quantidade)>1?`${i.quantidade}× `:'';
// M-743: na Descrição, a dica diz o título do anúncio ("Anúncio: …"); no Código, como antes.
function pvItemTip(i,anuncio=false){
 const own=`${anuncio&&i.nome?'Anúncio: ':''}${pvTimes(i)}${i.nome||i.sku}${i.nome?` (${i.sku})`:''}`;
 if(!i.kit||!Array.isArray(i.componentes)||!i.componentes.length)return own;
 return `${own} — ${i.componentes.map(c=>`${pvQtyNumber(c.quantidade)>1?`${c.quantidade}× `:''}${c.nome||c.sku} (${c.sku})`).join(' · ')}`;
}
// Uma linha por item (Produtos, SKU, categoria, condições, centro, tag), na mesma altura nas colunas.
// Produtos e SKU: o kit numa linha, com os de dentro na dica.
function pvLines(s,fn,{cls='',kitTip=false}={}){
 const items=pvItems(s),td=`<td class="pv-multi${cls?' '+cls:''}">`;if(!items.length)return `${td}${pvDash}</td>`;
 return `${td}${items.map(i=>{const t=fn(i),tip=t===pvDash?'':kitTip?pvItemTip(i,kitTip==='anuncio'):t;return `<span class="pv-linha"${pvTip(tip)}>${esc(t)}</span>`;}).join('')}</td>`;
}
// M-743 (10/12/2026): a coluna Descrição (a chave segue 'produtos': o Layout salvo abre igual) mostra a Descrição
// do produto no cadastro (Estoque › Produtos, o nome da linha da tabela de preços). Quem acha é o servidor
// (`descricao` de cada item: o registro do item ou, sem ele, o número pelas tags de Cadastros › Tag de envio),
// para todos, quem só consulta também; a tela só completa pelo código exato no cadastro carregado. Sem nada, o
// título do anúncio, como antes (nunca vazio). Nada de tirar o fim do código aqui: .us e outros fins fora da
// lista não são armazém.
let pvDescGuardada={de:null,exato:new Map()};
function pvDescricao(i){
 const sku=String(i?.sku||'').trim().toLowerCase();if(!sku)return '';
 const produtos=state?.products||[];
 if(pvDescGuardada.de!==produtos){
  const exato=new Map();
  for(const p of produtos){const nome=String(p.name||'').trim(),k=String(p.sku||'').trim().toLowerCase();if(productStatusOf(p)!=='deleted'&&nome&&k)exato.set(k,nome);}
  pvDescGuardada={de:produtos,exato};
 }
 return pvDescGuardada.exato.get(sku)||'';
}
const pvProdutoText=i=>`${pvTimes(i)}${String(i.descricao||'').trim()||pvDescricao(i)||i.nome||i.sku||pvDash}`;
// M-785: o símbolo da plataforma (o de sempre, storeMarks). Plataforma sem símbolo: a bolinha cinza com a inicial.
// O cadastro Plataforma de Cadastros › Contas (M-756) e a imagem dele (M-783) ainda não existem: quando entrarem,
// a imagem cadastrada passa na frente aqui.
// M-758/M-773: o nome é o do cadastro Plataforma (M-756): o que o servidor manda em cada pedido e, sem ele, o da tela.
const pvPlataformaNome=s=>String(s?.plataforma||nomePlataforma(s?.channel)||'').trim();
function pvPlataformaMarca(s){
 const nome=pvPlataformaNome(s);if(!nome)return '';
 if(storeMarks[String(s.channel||'').toLowerCase()])return storeMark(s.channel);
 return `<span class="pv-plataforma-inicial" role="img" aria-label="${esc(nome)}">${esc(nome.charAt(0).toUpperCase())}</span>`;
}
const pvLabel={aguardando:'Aguardando',disponivel:'Disponível'};
const PV_LABELS_OFF='A etiqueta não pode ser impressa no modo consulta.';
const pvLabelsOff=()=>typeof window.erpConsultaRefuses==='function'&&window.erpConsultaRefuses('POST','/api/erp-local/store-sales/labels');
// Cópia: a de hora em hora (`source`) e a venda guardada como lida de uma cópia, do Bling ou do UpSeller
// (`copia`, sem `source`): o ERP não lê essa conta — sem etiqueta para imprimir, sem "Ler na conta" (M-177
// item 8) e sem "Alterar" (M-180 item 5). O Cliente segue como sempre: só a de hora em hora não abre.
const pvCopia=s=>!!(s?.source||s?.copia);
function pvCell(c,s,key){
 const copied=pvCopia(s);
 switch(c.key){
  case 'data':return `<td>${esc(pvDay(s))}</td>`;
  case 'cliente':{
   // M-818 (12/12/2026, Eduardo: "quando clique no cliente, ele abra o mesmo resumo. E ao clicar novamente, ele tira o
   // resumo"): o nome abre o MESMO painel do número (data-pv-resumo, a chave da linha; pedidos2-paineis.js), com a
   // mesma regra do número para ser clicável (quem só consulta e não é das equipes de venda: só texto). Antes ele
   // trocava a tela pela ficha "Pedido de venda" de tela cheia (store-sales.js), que deixou de abrir por aqui.
   const buyer=s.buyer?esc(s.buyer):pvDash;
   if(pvConsulta()&&!pvConsultaAltera(s))return `<td${pvTip(s.buyer)}>${buyer}</td>`;
   return `<td><button type="button" class="pv-link pv-cliente" data-pv-resumo="${esc(key)}" title="${esc(`${s.buyer?`${s.buyer} — clique`:'Clique'} para ver o resumo do pedido`)}">${buyer}</button></td>`;
  }
  case 'total':return `<td class="pv-right">${pvMoney(s.total)}</td>`;
  // M-696: o Valor do conserto (1.234,56), com a classe e o alinhamento do Total; sem valor, "—".
  case 'reembolso':{
   const v=pvReembolsoOf(s),numero=String(s.number??s.bling_number??'').trim(),abre=numero&&pvComReembolsos();
   const dentro=v===null?pvDash:`<span class="pr-valor ${v<0?'is-neg':'is-pos'}">${esc(pvComSinal(v))}</span>`;
   const dica=v===null&&pvReemb.state==='erro'?PV_REEMBOLSO_ERRO:PV_REEMBOLSO_DICA;
   if(!abre)return `<td class="pv-right"${v===null?'':' data-pv-reembolso'}${pvTip(dica)}>${dentro}</td>`;
   return `<td class="pv-right pv-reembolso-celula"${v===null?'':' data-pv-reembolso'}><button type="button" class="pv-link" data-pv-reembolso-abrir="${esc(numero)}" title="${esc(dica)}" aria-label="Reembolsos do pedido ${esc(pvPedidoTexto(s))}">${dentro}</button></td>`;
  }
  case 'previsao_entrega':return `<td>${s.previsao_entrega?esc(s.previsao_entrega):pvDash}</td>`;
  case 'status':{
   const caso=pvStatusOf(s),texto=pvStatusTexto(s);
   if(!texto&&!caso)return `<td>${pvDash}</td>`;
   // Sem a rota (API antiga ou fora do ar) não há o que abrir: só o texto. Na consulta, também só o texto.
   if(pvStatus.state==='erro'||pvConsulta())return `<td${pvTip(texto)}>${esc(texto||pvDash)}</td>`;
   // 09/12/2026: a localização saiu daqui (da dica e do painel) e é a coluna Localização do Layout.
   const dica=`${texto||'Sem status'} — clique para ver o status e o envio`;
   return `<td><button type="button" class="pv-link pv-status" data-pv-status="${esc(key)}" title="${esc(dica)}">${esc(texto||pvDash)}</button></td>`;
  }
  case 'localizacao':{
   // A mesma leitura do Status (pvStatusEnsure). A célula corta o texto comprido; a dica o traz inteiro.
   const onde=String(pvStatusOf(s)?.localizacao||'');
   return onde?`<td class="pv-localizacao"${pvTip(onde)}>${esc(onde)}</td>`:`<td>${pvDash}</td>`;
  }
  case 'envio':{
   const e=pvEnvioOf(s);if(!e)return `<td>${pvDash}</td>`;
   // 14/12/2026: na consulta, só o envio próprio de quem tem a linha Envios Melhor Envio dos grupos abre o painel.
   const me=typeof pmeServe==='function'&&pmeServe(s,e);
   if(pvConsulta()&&!me)return `<td class="pv-envio${e.modo==='flex'?' is-flex':''}${e.fonte==='cadastro'?' is-cadastro':''}"${pvTip(pvEnvioDica(e))}>${esc(e.nome)}</td>`;
   // 03/12/2026: o clique abre o painel "Envio do pedido N" (pedidos2-paineis.js).
   return `<td class="pv-envio${e.modo==='flex'?' is-flex':''}${e.fonte==='cadastro'?' is-cadastro':''}"><button type="button" class="pv-link pv-envio-botao" data-pv-envio="${esc(key)}" title="${esc(`${pvEnvioDica(e)} — clique para ${me?'ver o envio e fazer a etiqueta':'ver o envio, o status e o chamado'}`)}">${esc(e.nome)}</button></td>`;
  }
  case 'situacao':{
   const name=s.bling_situation!==null&&s.bling_situation!==undefined&&s.bling_situation!==''?String(pvNames()[String(s.bling_situation)]||s.bling_situation):'';
   if(!s.bling_number)return `<td>${pvDash}</td>`;
   // 14/12/2026 (Marco: "tem que deixar as equipes mudar a situação"): na consulta, o painel abre para quem mexe nos
   // produtos do pedido (as três equipes de venda, pvConsultaAltera); para os outros, só o texto.
   if(pvConsulta()&&!pvConsultaAltera(s)||pvPresencial(s))return `<td${pvTip(name)}>${esc(name||pvDash)}</td>`;
   return `<td><button type="button" class="pv-link pv-situacao" data-pv-situacoes="${esc(key)}" title="Clique para ver as situações do pedido">${esc(name||pvDash)}</button></td>`;
  }
  // M-785: só o símbolo, centralizado, com o nome da plataforma na dica; sem plataforma, "—".
  case 'plataforma':{const nome=pvPlataformaNome(s);return nome?`<td class="pv-plataforma" title="${esc(nome)}" data-pv-plataforma="${esc(s.channel||'')}">${pvPlataformaMarca(s)}</td>`:`<td class="pv-plataforma">${pvDash}</td>`;}
  // M-785: só o nome da conta (o símbolo foi para a coluna Plataforma); a dica segue "Plataforma · Conta".
  case 'conta':return `<td title="${esc(`${pvPlataformaNome(s)} · ${pvContaNome(s)}`)}"><span class="pv-conta"><span class="pv-conta-nome">${esc(pvContaNome(s)||pvDash)}</span></span></td>`; // M-970
  case 'produtos':return pvLines(s,pvProdutoText,{kitTip:'anuncio',cls:'desc-inteira'});
  case 'sku':return pvLines(s,i=>i.sku||pvDash,{cls:'pv-mono',kitTip:true});
  case 'qtd':return pvLines(s,i=>i.quantidade||pvDash,{kitTip:true});
  case 'categoria_venda':return pvLines(s,i=>pvCategoriaVenda(i.sku)||pvDash);
  case 'produtos_categoria':return pvLines(s,i=>i.categoria||pvDash);
  case 'produtos_condicoes':return pvLines(s,i=>pvCondicoes(i.sku).join(', ')||pvDash);
  case 'centro_custo':return pvLines(s,i=>pvCentro(i.sku)||pvDash);
  case 'tag_envio':return pvLines(s,i=>i.tag||pvDash);
  case 'cep':return `<td class="pv-mono">${esc(s.cep||pvDash)}</td>`;
  case 'imprimir':{
   // 08/12/2026 (Marco: "tem que permitir eles de imprimirem aqui então, como é lá" e, vendo o selo pequeno,
   // "queria um botão, só que no novo estilo visual, se adaptando à cor, pra ficar mais fácil de visualizar,
   // mesmo outra coluna"): com a etiqueta guardada no sistema, o botão abre o mesmo PDF do Controle de
   // Estoque, em qualquer modo e também na venda de uma cópia ou que já saiu (a etiqueta é a do sistema, não
   // a lida na conta). A caixinha avisa que a última página vai dentro da caixa.
   const x=pvExpOf(s);if(pvPresencial(s)||!x?.etiqueta_em)return pvExpVazio();
   // 11/12/2026: Aguardando cancelamento e Cancelado não imprimem (para ninguém): o nome no lugar do botão.
   const sem=pvSemImpressao(x,s);if(sem)return `<td class="pv-sem-impressao"${pvTip(PV_IMPRIMIR_CANCELAMENTO)} data-pv-imprimir-cancelamento>${esc(sem)}</td>`;
   if(x.restrita)return `<td${pvTip(PV_IMPRIMIR_RESTRITA)} data-pv-imprimir-restrita>${pvDash}</td>`;
   return `<td><a class="pv-imprimir" data-pv-imprimir="${esc(s.bling_number)}" href="${esc(pvEtiquetaUrl(s.bling_number))}" target="_blank" rel="noopener" title="${esc(x.nf_caixa?PV_IMPRIMIR_CAIXA:PV_IMPRIMIR)}">${PV_IMPRESSORA}Imprimir${x.nf_caixa?PV_CAIXA:''}</a></td>`;
  }
  case 'etiqueta':{
   const hora=pvEtiquetaHora(s);
   if(s.etiqueta==='disponivel'&&!copied){
    // No modo consulta o servidor recusa a etiqueta (baixar no Mercado Livre a marca como impressa lá):
    // "Disponível" sem clique, com o motivo na dica, em vez de um clique que sempre recusa.
    // Quem só consulta imprime a etiqueta guardada no sistema (a coluna Imprimir), não a lida na conta.
    if(pvConsulta())return `<td>Disponível${hora&&' '+hora}</td>`;
    if(pvLabelsOff())return `<td title="${esc(PV_LABELS_OFF)}">Disponível${hora&&' '+hora}</td>`;
    return `<td><button type="button" class="pv-link pv-etiqueta" data-pv-label="${esc(key)}" title="Clique para imprimir a etiqueta">Disponível</button>${hora&&' '+hora}</td>`;
   }
   // Sem palavra (o pedido já saiu, por exemplo), a hora fica sozinha, como no Controle de Estoque.
   const palavra=pvLabel[s.etiqueta]||'';
   return `<td>${palavra?esc(palavra):hora?'':pvDash}${hora&&(palavra?' ':'')+hora}</td>`;
  }
  case 'impressao':{
   const em=pvExpOf(s)?.impressa_em;if(!em||!pvQuando(em))return pvExpVazio();
   return `<td title="${esc(`Etiqueta impressa em ${pvDiaAnoHora(em)}`)}">${esc(pvHoraCurta(em))}</td>`;
  }
  case 'corte':{
   const x=pvExpOf(s);if(!x?.corte||!pvQuando(x.corte))return pvExpVazio();
   // Vencido e o pedido ainda por sair: em vermelho, como os grupos graves da Logística.
   const atrasado=x.a_enviar===true&&new Date(x.corte).getTime()<Date.now(),texto=esc(pvDiaHora(x.corte));
   return `<td title="${esc(pvCorteDica(x,atrasado))}"${atrasado?' data-pv-corte-atrasado':''}>${atrasado?`<span class="pv-linha pv-log-grave">${texto}</span>`:texto}</td>`;
  }
  case 'video_envio':case 'video_devolucao':return pvVideoCell(s,c.key);
  case 'devolucao':return typeof pvDevolucaoCell==='function'?pvDevolucaoCell(s):`<td>${pvDash}</td>`;
  case 'nota':return pvNfCell(s);
  case 'logistica':{
   const grupos=pvGruposDoPedido(s);
   // Sem a leitura do DaVinci não dá para dizer que o pedido está fora dos grupos: "—" com o motivo.
   if(!grupos.length)return `<td${pvUrg.state==='erro'?pvTip('Não foi possível ler a Logística agora.'):''}>${pvDash}</td>`;
   // M-786: só "Atenção" (em vermelho se algum grupo é grave); os grupos, com as explicações, ficam na dica.
   const dica=grupos.map(g=>g.dica?`${g.nome}: ${g.dica}`:g.nome).join('\n');
   return `<td class="pv-logistica" title="${esc(dica)}" data-pv-monitorar="${esc(grupos.map(g=>g.chave).join(' '))}"><span class="pv-linha${grupos.some(g=>g.grave)?' pv-log-grave':''}">Atenção</span></td>`;
  }
  case 'chamado':{
   const ch=s.bling_number||s.number?pvChamadoOf(s):null;
   if(!ch)return `<td>${pvDash}</td>`;
   const word=ch.estado==='aberto'?'Aberto':'Encerrado';
   return `<td title="${esc(`Chamado ${ch.chamado||'sem número'}${ch.origem_nome?` · ${ch.origem_nome}`:''}`)}">${word}</td>`;
  }
 }
 return '<td></td>';
}
function pvRow(s){
 const key=pvSaleKey(s),open=typeof pvPainel!=='undefined'&&pvPainel&&pvPainel.chave===key?pvPainel.tipo:'';
 const consulta=pvConsulta();
 const pick=pvImprime()?`<td class="pv-pick"><input type="checkbox" data-pv-pick="${esc(key)}" ${pvPicks.has(key)?'checked':''} aria-label="Marcar o pedido ${esc(pvPedidoTexto(s))}"></td>`:'';
 // A dica: o número e a situação NA CONTA (status_nome). Nas cópias ela vem vazia de propósito (o status
 // é "Cópia do Bling"/"Cópia do UpSeller"): só o número.
 // M-1045: o nº que aparece (o da plataforma; no balcão, o que a venda tem), sem símbolo (há a coluna Plataforma).
 const visivel=pvNumeroVisivel(s);
 const tip=`${visivel}${s.status_nome?` · ${s.status_nome}`:''} — clique para ver o resumo do pedido`;
 // Ao lado, o botão que copia o número (30/11/2026: o clique no número abre o resumo); a cópia é a do
 // [data-copy] de todas as telas (chrome.js), que não deixa o clique chegar ao número.
 const copy=visivel?`<button type="button" class="pv-copiar" data-copy="${esc(visivel)}" title="Copiar o número do pedido" aria-label="Copiar o número do pedido ${esc(visivel)}">${icon('copy')}</button>`:'';
 // Quem só consulta não abre o resumo: o número é só texto (com o botão de copiar). 11/12/2026: menos as três
 // equipes de venda (pvConsultaAltera), que abrem o painel reduzido do pedido para alterar os produtos.
 const textoResumo=visivel||pvDash;
 const number=consulta&&!pvConsultaAltera(s)?`<td class="pv-numero"><span class="pv-pedido"><span class="pv-num pv-mono"${pvTip(s.status_nome?`${visivel} · ${s.status_nome}`:'')}>${esc(visivel||pvDash)}</span>${copy}</span></td>`:`<td class="pv-numero"><span class="pv-pedido"><button type="button" class="pv-link pv-num pv-mono" data-pv-resumo="${esc(key)}" title="${esc(tip)}">${esc(textoResumo)}</button>${copy}</span></td>`;
 return `<tr data-pv-row="${esc(key)}"${open?` class="is-open" data-pv-open="${open}"`:''}>${pick}${number}${pvVisible().map(c=>pvCell(c,s,key)).join('')}${PV_RESTO_TD}</tr>`;
}
// 30/11/2026: a coluna do resto. As colunas à vista ficam com as larguras pedidas e esta, vazia e sem
// largura, leva o que sobrar da moldura: o cabeçalho cinza e as linhas vão até a borda (antes a tabela
// parava na última coluna e sobrava branco à direita). Em tela estreita ela some (0 px) e a moldura rola.
// 03/12/2026 (pedido do dono): com o painel fechado a lista vai até o fim da tela, como a de Estoque. Aberto o
// painel (480px à direita), o conteúdo recua e a lista encolhe. De 30/11 até aqui a lista guardava o lugar do
// painel mesmo fechado, com a dica nele.
// M-693 (10/12/2026): a dica ("Clique no pedido, na situação, no status ou no envio para ver os detalhes"), que
// ficava numa linha antes da barra, saiu (regra 9 do padrão: sem frase embaixo do título); no lugar dela, as
// subabas Manutenção | Pedidos (pvSubabas).
const PV_RESTO_TD='<td class="pv-resto" aria-hidden="true"></td>';
function pvTable(){
 const cols=pvVisible(),rows=storeSales?.items||[],keys=rows.map(pvSaleKey),all=keys.length>0&&keys.every(k=>pvPicks.has(k));
 const marca=pvImprime(),arrasta=!pvSemLayout();
 const head=`${marca?`<th class="pv-pick"><input type="checkbox" data-pv-pick-all ${all?'checked':''} aria-label="Marcar os pedidos desta página"></th>`:''}<th class="pv-numero">Pedido marketplace</th>${cols.map(c=>`<th data-column="${c.key}"${arrasta?ordemTh(PV_ORDEM,c.key):''}${['total','reembolso'].includes(c.key)?' class="pv-right"':''}${c.key==='reembolso'?pvTip(PV_REEMBOLSO_DICA):c.head!==c.label?` title="${esc(c.label)}"`:''}${pvOrdemDe(c.key)?` aria-sort="${pvOrdemDe(c.key)==='asc'?'ascending':'descending'}"`:''}>${pvCabecalho(c)}</th>`).join('')}<th class="pv-resto" aria-hidden="true"></th>`;
 const vazio=storeSales?'Nenhum pedido com estes filtros.':pvLoad.error?'':'Carregando os pedidos…';
 const body=rows.length?rows.map(pvRow).join(''):`<tr class="pv-vazio"><td colspan="${cols.length+(marca?3:2)}">${esc(vazio)}</td></tr>`;
 return `<div class="p2-frame p2-list-frame pv-frame" data-pv-frame><table class="p2-grid pv-grid"><colgroup>${marca?'<col class="pv-col-pick">':''}<col class="pv-col-pedido_marketplace">${cols.map(c=>`<col class="pv-col-${c.key}">`).join('')}<col class="pv-col-resto"></colgroup><thead><tr>${head}</tr></thead><tbody>${body}</tbody></table></div>`;
}
// 30/11/2026: o pedido buscado pelo número inteiro (o do marketplace ou o do sistema) aparece mesmo fora
// dos filtros marcados (a lista abre em "Em aberto" e um pedido antigo, já entregue, não era achado). A
// tela diz quantos vieram assim, para ninguém estranhar a situação diferente da marcada.
function pvForaDoFiltro(){
 const n=Number(storeSales?.fora_do_filtro)||0;if(!n)return '';
 return `<p class="pv-fora-do-filtro" data-pv-fora>${n===1?'1 pedido achado pelo número, fora dos filtros marcados.':`${qty(n)} pedidos achados pelo número, fora dos filtros marcados.`}</p>`;
}
function pvPager(){
 const total=Number(storeSales?.total||0),offset=storeSalesOffset,from=total?offset+1:0,to=Math.min(offset+PV_PAGE,total);
 return `<div class="lst-pager pv-pager"><span>${qty(from)}–${qty(to)} de ${qty(total)}</span><div><button type="button" class="lst-page" data-pv-page="-1" ${offset<=0?'disabled':''}>Anterior</button><button type="button" class="lst-page" data-pv-page="1" ${offset+PV_PAGE>=total?'disabled':''}>Próxima</button></div></div>`;
}
// O acesso ao Flex (GET /api/flex/acesso) libera o grupo "Flex" do filtro Situação e o Raio-X no painel do Envio.
function pvFlexAcesso(){if(typeof flexAcessoEnsure==='function')flexAcessoEnsure();}
// O acesso chegou depois do primeiro desenho: a tela redesenha (o menu Situação ganha o grupo do Flex).
function pvVistaChegou(){if(pvNaTela())pvRender();}
function storeSalesPage(){
 pvSubabaDaPessoa();
 // M-693: a subaba Manutenção (também no modo consulta); o painel do pedido e a ficha da venda são da Pedidos.
 if(pvSubaba==='manutencao'&&(pvConsulta()||!storeSaleDetail))return pvManutencaoPage();
 // M-724: a subaba Gerente (também no modo consulta), do mesmo jeito.
 if(pvSubaba==='gerente'&&(pvConsulta()||!storeSaleDetail))return pvGerentePage(pvConsulta());
 // M-748: a subaba Reembolsos (no Pedidos inteiro e, no de consulta, para as equipes de venda).
 if(pvSubaba==='reembolsos'&&!storeSaleDetail)return prPagina();
 // M-794: a subaba Logística (as regras de status da Logística › Status do DaVinci; pedidos2-logistica.js).
 if(pvSubaba==='logistica'&&!storeSaleDetail)return plPagina();
 // M-868: a subaba Devolução (as peças devolvidas e o Financeiro por pedido; pedidos2-devolucoes.js).
 if(pvSubaba==='devolucao'&&!storeSaleDetail)return pdoPagina();
 if(pvConsulta()){
  // Quem só consulta: a lista e o que o DaVinci guarda dos pedidos da página; nada da Logística, do Flex ou do ERP.
  loadStoreSales();
  if(PV_EXP_COLUNAS.some(pvShown))pvExpEnsure();
  // 16/12/2026 (Eduardo, na tela do Churchill: o Filtrar do Monitorar ficava em "Carregando…"): este ramo não lia o
  // Monitorar, a Localização nem a Nota que a consulta ganhou de manhã. O Monitorar é lido com a coluna à vista, com
  // o Filtrar dele aberto no Layout ou com um grupo marcado (a lista espera por ele: loadStoreSales).
  if(pvShown('status')||pvShown('envio')||pvShown('localizacao'))pvStatusEnsure();
  // 17/12/2026: também com o Filtrar aberto no menu Filtros (sem Layout: pvCaixaAberta) e com o menu Envio da barra
  // aberto ou algum modo marcado (a lista espera por ele, como pelo Monitorar).
  if(pvShown('logistica')||pvCaixaAberta('logistica')||pvLogistica.size||pvMenu==='envio'||pvEnvio.size)pvUrgEnsure();
  if(pvShown('nota'))pvNfEnsure(); // M-808: só abre com a caixinha Notas fiscais (pvColunaAberta)
  if(pvShown('chamado'))pvChamadosConsultaEnsure();
  if(pvShown('reembolso'))pvReembolsoEnsure();
  // 17/12/2026: o catálogo do Filtrar (pvCatalogoEnsure) só com um desses Filtrar aberto ou ligado; nunca só por a coluna
  // estar à vista (as células vêm com a lista).
  if(PV_RULE_COLUMNS.some(k=>pvCaixaAberta(k)||pvLayoutOn(k))||PV_LAYOUT_SKUS.some(pvCaixaAberta))pvRulesEnsure();
  const erro=pvLoad.error?`<p class="lst-erro" role="alert">${esc(pvLoad.error)} <button type="button" class="lst-link" data-pv-retry>Tentar de novo</button></p>`:'';
  return `<section class="native-list pv-list pv-consulta${pvImprime()?'':' pv-sem-pick'}${(pvLoad.loading||pvLoad.waiting)&&storeSales?' is-loading':''}" data-pv-consulta>${pvSubabas()}${pvBar()}${erro}${pvForaDoFiltro()}<div class="pv-split"><div class="pv-split-list">${pvTable()}${pvPager()}</div></div></section>`;
 }
 if(storeSaleDetail)return storeSaleDetailPage(storeSaleDetail);
 if(pvNoFlex()){
  // A transportadora do Flex é lida com o Flex aberto (como na Logística).
  if(typeof fpTkEnsure==='function')fpTkEnsure();
  return `<section class="native-list flex-list pv-flex" data-flex-sub-atual="pedidos">${pvOwnTab()?salesTabs():''}${flexPedidosPage()}</section>`;
 }
 loadStoreSales();
 // O DaVinci só é lido quando a tela precisa: a coluna à vista ou o filtro dela aberto no Layout.
 const need=key=>pvShown(key)||pvCaixaAberta(key);
 if(PV_RULE_COLUMNS.some(need))pvRulesEnsure();
 if(need('chamado'))pvChamadosEnsure();
 for(const [tipo,{colunas}] of Object.entries(PV_TODOS))if(colunas.some(pvFiltroUsado))pvTodosEnsure(tipo); // M-913 (o Status: pvUrgEnsure)
 if(pvShown('status')||pvShown('envio')||pvShown('localizacao'))pvStatusEnsure();
 if(PV_EXP_COLUNAS.some(pvShown))pvExpEnsure();
 if(pvShown('reembolso'))pvReembolsoEnsure();
 if(pvShown('nota'))pvNfEnsure(); // M-808
 // Os casos do Flex só são lidos quando o menu Situação abre (ou com um grupo do Flex marcado, em loadStoreSales).
 // Quem só consulta não chega aqui (o ramo dela, acima, lê o Monitorar e o Envio só quando a tela precisa).
 pvUrgEnsure();pvFlexAcesso();if(pvMenu==='situacao')pvFlexEnsure();
 const erro=pvLoad.error?`<p class="lst-erro" role="alert">${esc(pvLoad.error)} <button type="button" class="lst-link" data-pv-retry>Tentar de novo</button></p>`:'';
 return `<section class="native-list pv-list${(pvLoad.loading||pvLoad.waiting)&&storeSales?' is-loading':''}">${pvOwnTab()?salesTabs():''}${pvSubabas()}${pvBar()}${erro}${pvForaDoFiltro()}<div class="pv-split"><div class="pv-split-list">${pvTable()}${pvPager()}</div></div></section>`;
}

// ─── Desenho, foco e rolagem ─────────────────────────────────────────────────────────────────────
// Redesenha mantendo o foco (e o cursor) onde a pessoa estava, a rolagem da página, a da moldura e as do Layout: a do
// menu e a de cada "Filtrar" aberto (busca nova de Produtos ou SKU volta ao alto).
const PV_FOCUS_ATTRS=['data-pv-focus','data-pv-option','data-pv-column','data-pv-grupo','data-pv-layout-filter','data-pv-all','data-pv-none','data-pv-lall','data-pv-lnone','data-pv-lvalue','data-pv-skuopt','data-pv-menu','data-pv-page','data-pv-pick','data-pv-pick-all','data-pv-layout-all','data-pv-layout-none','data-pv-ordem-original','data-pv-excel','data-pv-reembolso-incluir','data-pv-refresh','data-pv-data-clear','data-pv-data-atalho','data-pv-data-por','data-pv-total-op'];
const pvSel=v=>String(v).replace(/["\\]/g,'\\$&');
function pvFocusOf(el){
 if(!el||el===document.body||!el.getAttribute||!el.closest?.('#content'))return '';
 const attr=PV_FOCUS_ATTRS.find(a=>el.hasAttribute(a));if(!attr)return '';
 const value=['data-pv-option','data-pv-lvalue','data-pv-skuopt'].includes(attr)?`[value="${pvSel(el.value)}"]`:'';
 return `[${attr}="${pvSel(el.getAttribute(attr))}"]${value}`;
}
const PV_QUERY_BOX='form[data-pv-bar] [name=query]';
let pvFrameLeft=0;
// 01/12/2026 (pedido do dono: "aparecer direto as tabelas"): a lista não depende do estado (2,8 MB, de 1
// a 3 s em produção) para ser desenhada. Antes do primeiro estado ela desenha só o próprio conteúdo: a
// barra e a tabela aparecem na hora, dizendo "Carregando os pedidos…", e enchem quando a lista chega
// (~0,5 s). Quando o estado chega, o desenho de sempre (render) assume, com o mesmo conteúdo.
function pvSemEstado(){
 if(ordemEspera())return; // M-466: com uma linha do Layout na mão, o desenho espera soltar
 if(!pvNaTela())return;
 document.body.dataset.ordersView='store';
 content.innerHTML=storeSalesPage();
 pvAfterRender();
 // M-724: o quadro do Gerente da Pedidos (gerente.js) aparece ou some depois de cada desenho.
 if(typeof gerenteAfterRender==='function')gerenteAfterRender();
}
// O Pedidos de quem só consulta (nível "movimentacao", sem o estado do ERP): a tela é só a lista.
// 11/12/2026 (Eduardo, sobre o pessoal dos armazéns: "preciso que eles possam ver a situação também em aberto...
// travar nas 3"): o armazém lê só Em aberto, Em digitação e Em andamento (o servidor cerca a lista; o /me conta em
// colunas.pedidos.situacoes). Para ele a tela abre com as três de uma vez, sem o filtro de fábrica em Em aberto
// (storeSituation, store-sales.js); o botão Situação continua ali para ele ficar com uma só. Uma vez por abertura.
// Com nada marcado, o corpo leva as três (pvBody): a aba não depende só da cerca do servidor.
let pvSituacaoDoArmazemPosta=false;
function pvSituacaoDoArmazem(){
 if(pvSituacaoDoArmazemPosta||!pvConsulta()||!pvDoGrupo().situacoes)return;
 pvSituacaoDoArmazemPosta=true;storeSituation=null;
}
function pvConsultaDesenhar(){
 if(ordemEspera())return;
 pvSituacaoDoArmazem();
 page='orders';salesView='store';storeSaleDetail=null;
 const b=document.body;b.dataset.screen='orders';b.dataset.ordersView='store';b.dataset.productsTab='';b.dataset.productEditor='false';
 document.getElementById('title').textContent='Pedidos';document.getElementById('subtitle').textContent='';
 content.innerHTML=storeSalesPage();
 pvAfterRender();
 // M-724: o quadro do Gerente da Pedidos (gerente.js) aparece ou some depois de cada desenho.
 if(typeof gerenteAfterRender==='function')gerenteAfterRender();
}
function pvConsultaAbrir(){
 page='orders';salesView='store';storeSaleDetail=null;
 try{history.replaceState(null,'',`${location.pathname}${location.search}#orders/store`);}catch(_){}
 pvRender();
}
// A etiqueta chega sozinha: a lista de quem só consulta relê a cada minuto, com a aba à vista, sem menu aberto,
// sem PDF sendo gerado e sem ninguém digitando.
setInterval(()=>{
 if(!pvConsulta()||!pvOnList()||document.hidden||pvMenu||pvEtqBusy||ordemEspera())return;
 const f=document.activeElement;if(f&&['INPUT','SELECT','TEXTAREA'].includes(f.tagName)&&f.type!=='checkbox')return;
 if(document.querySelector('[role=dialog],.occ-backdrop'))return;
 pvConsultaReler();
},60000);
function pvRender(){
 if(erpNivel!=='completo'&&!pvConsulta())return; // M-258: só a Movimentação (ou o nível ainda lendo); 09/12/2026: e o Pedidos de consulta
 const a=document.activeElement,selector=pvFocusOf(a);let pos=null;
 if(selector&&a.dataset.pvFocus)try{pos=[a.selectionStart,a.selectionEnd];}catch(_){}
 const typed=selector&&a.matches?.(PV_QUERY_BOX)?a.value:null,y=window.scrollY;
 const rolagens=['[data-pv-menu-box="layout"]','[data-pv-menu-box="filtros"]',...a?.matches?.('[data-pv-skuq]')?[]:[...pvLayoutOpen].map(k=>`[data-pv-layout-box="${k}"] .p2-layout-values`)].map(s=>[s,document.querySelector(s)?.scrollTop]);
 if(pvConsulta())pvConsultaDesenhar();else if(state)render();else pvSemEstado();
 for(const [s,top] of rolagens){const el=document.querySelector(s);if(el&&top)el.scrollTop=top;}
 if(window.scrollY!==y)try{window.scrollTo(0,y);}catch(_){}
 if(!selector)return;
 const el=document.querySelector(selector);if(!el||el.disabled)return;
 if(typed!==null&&el.matches(PV_QUERY_BOX))el.value=typed;
 el.focus();if(pos&&pos[0]!==null&&pos[0]!==undefined)try{el.setSelectionRange(pos[0],pos[1]);}catch(_){}
}
// Troca de vista: fecha o que estava aberto na que sai (menu, painel do lado) e desenha a outra. Sem botão na
// tela desde 03/12/2026 (a aba "Pedidos Flex" saiu): só os testes chamam.
function pvTrocarVista(nova){
 nova=nova==='flex'?'flex':'todos';if(nova===pvVista||!pvNaTela())return;
 pvVista=nova;pvMenu='';if(typeof pvPainelFechar==='function')pvPainelFechar();
 if(typeof fpMenu!=='undefined')fpMenu='';
 pvRender();
}
function pvMenuClose(){
 if(!pvMenu)return;
 pvMenu='';document.querySelector('[data-pv-menu-box]')?.remove();
 document.querySelectorAll('[data-pv-menu]').forEach(b=>b.setAttribute('aria-expanded','false'));
}
// Depois de cada desenho (app.js render): a largura mínima da tabela (a soma das colunas à vista: abaixo
// dela a moldura rola), a rolagem da moldura de volta e o menu aberto dentro da janela. A tabela ocupa a
// moldura inteira (o width:100% do .p2-grid) e a sobra vai toda para a coluna do resto, então as larguras
// pedidas valem em qualquer tela.
function pvAfterRender(){
 if(salesView!=='store'||storeSaleDetail){if(typeof pvPainelFechar==='function')pvPainelFechar();return;}
 // M-694: a subaba Manutenção tem as larguras e os menus dela (pedidos2-manutencao.js).
 if(pvSubaba==='manutencao'){if(typeof pmDepois==='function')pmDepois();return;}
 // M-724: na Gerente não há tabela nem menu desta tela (o quadro é do gerente.js).
 if(pvSubaba==='gerente'){if(typeof pvPainelFechar==='function')pvPainelFechar();return;}
 // M-748: a Reembolsos tem a tabela e os menus dela (pedidos2-reembolsos.js).
 if(pvSubaba==='reembolsos'){if(typeof pvPainelFechar==='function')pvPainelFechar();if(typeof prDepois==='function')prDepois();return;}
 // M-794: a Logística também (pedidos2-logistica.js).
 if(pvSubaba==='logistica'){if(typeof pvPainelFechar==='function')pvPainelFechar();if(typeof plDepois==='function')plDepois();return;}
 // M-868: a Devolução também (pedidos2-devolucoes.js).
 if(pvSubaba==='devolucao'){if(typeof pvPainelFechar==='function')pvPainelFechar();if(typeof pdoDepois==='function')pdoDepois();return;}
 const table=document.querySelector('table.pv-grid');
 // 03/12/2026: --pv-outras = as colunas à vista fora o Status. O Status (bling-layout.css) usa só a sobra
 // delas: ligar uma coluna no Layout (a Logística, por exemplo) encolhe o Status em vez de fazer a lista rolar.
 // M-658 (08/12/2026): a coluna Produtos mostra cada item inteiro, sem "…": os 300px de sempre ou a largura do
 // maior item da página aberta, com o "N× " (descLargura, product-list.js); os itens continuam um embaixo do outro.
 if(table){const vis=pvVisible(),coluna=table.querySelector('col.pv-col-produtos');
  const larga=c=>c.key==='produtos'&&coluna?descLargura('pedidos',[...table.querySelectorAll('td.desc-inteira>.pv-linha')].map(e=>e.textContent),c.width):c.width;
  const produtos=vis.find(c=>c.key==='produtos');if(produtos&&coluna)coluna.style.width=`${larga(produtos)}px`;
  const px=(pvImprime()?PV_PICK_COL:0)+PV_NUMBER_COL+vis.reduce((n,c)=>n+larga(c),0);table.style.minWidth=`${px}px`;table.style.width='100%';table.style.setProperty('--pv-outras',`${px-vis.filter(c=>c.key==='status').reduce((n,c)=>n+c.width,0)}px`);pvAlinharCopiar(table);}
 const frame=document.querySelector('[data-pv-frame]');if(frame&&pvFrameLeft)frame.scrollLeft=pvFrameLeft;
 const box=document.querySelector('[data-pv-menu-box]');
 if(box){box.style.transform='';const r=box.getBoundingClientRect(),w=document.documentElement.clientWidth;if(r.width&&w){let dx=0;if(r.right>w-8)dx=w-8-r.right;if(r.left+dx<8)dx=8-r.left;if(dx)box.style.transform=`translateX(${Math.round(dx)}px)`;}}
}
document.addEventListener('scroll',e=>{const t=e.target;if(t&&t.nodeType===1&&t.matches('[data-pv-frame]'))pvFrameLeft=t.scrollLeft;},true);

// M-784 e M-785 (11/12/2026): os botões de copiar um embaixo do outro em todas as linhas da página. O número de cada
// linha (.pv-num) fica com a largura do maior número da página (--pv-num-l, lida pelo bling-layout.css) e o botão vem
// logo depois; maior que a coluna, todos encolhem igual. Vale para a Pedidos e para a Manutenção.
function pvAlinharCopiar(table){
 if(!table)return;
 table.style.removeProperty('--pv-num-l');
 // Medido em negrito (.pv-medindo): o número do pedido aberto no painel fica em negrito e, com a largura do texto
 // comum, saía cortado com "…".
 table.classList.add('pv-medindo');
 const maior=Math.max(0,...[...table.querySelectorAll('tbody .pv-pedido>.pv-num')].map(e=>Math.ceil(e.getBoundingClientRect?.().width||0)));
 table.classList.remove('pv-medindo');
 if(maior)table.style.setProperty('--pv-num-l',`${maior}px`);
}

// ─── Atualizar com as plataformas (M-1096, 18/12/2026) ───────────────────────────────────────────
// Aprovado pelo dono com as fotos da Logística ("Os demais botões estão aprovados para barra e painel"). Para quem tem o
// Pedidos inteiro, o Atualizar da barra faz o de sempre (a nota, o corte e o #refresh) e, na hora do clique, pede ao
// DaVinci a consulta às plataformas dos pedidos da página à vista (POST /api/pedidos-venda/atualizar-status, M-1095):
// só Mercado Livre, Shopee, TikTok e Amazon; a Temu fica fora (o Atualizar status do pedido, no painel Envio, a consulta).
// A cerca da equipe é do servidor, que conta o que passou. Enquanto o serviço roda, o botão diz "Atualizando…" e não
// desliga: outro clique só relê a lista. O andamento é lido de 3 em 3 s; no fim, com a lista à vista, ela é relida, o
// painel Status ou Envio aberto também, e o aviso diz quantos foram conferidos e quantos mudaram. Fora da lista, para.
// Quem só consulta: o Atualizar de antes, sem consulta às plataformas.
const PV_ATUALIZAR_NOMES=[['shopee','Shopee'],['tiktok','TikTok'],['ml','Mercado Livre'],['amazon','Amazon']];
const PV_ATUALIZAR_CHAVES={'mercado livre':'ml',mercadolivre:'ml',ml:'ml',shopee:'shopee',tiktok:'tiktok','tik tok':'tiktok','tiktok shop':'tiktok',amazon:'amazon',temu:'temu'};
const PV_ATUALIZAR_ESPERA=3000,PV_ATUALIZAR_LIMITE=5*60*1000;
const PV_ATUALIZAR_JA='Já está atualizando. Tente daqui a pouco.';
const PV_ATUALIZAR_SEM_FIM='Não foi possível acompanhar a consulta às plataformas; a lista foi relida.';
let pvAtualizando=null; // {job, desde, timer} enquanto o lote roda
// A plataforma do pedido pelo nome do cadastro (pvPlataformaNome) e, com um nome que a régua não conhece, pelo código.
const pvAtualizarChave=s=>PV_ATUALIZAR_CHAVES[pvPlataformaNome(s).toLowerCase()]||PV_ATUALIZAR_CHAVES[String(s?.channel||'').trim().toLowerCase()]||'';
// Os números da página como a coluna Status os lê (pvStatusEnsure), só das 4 plataformas do lote.
function pvAtualizarLoteDaPagina(){
 const numeros=new Set();let temu=false;
 for(const s of storeSales?.items||[]){
  const n=String(s.bling_number||'');if(!/^\d{1,20}$/.test(n))continue;
  const k=pvAtualizarChave(s);if(k==='temu')temu=true;else if(PV_ATUALIZAR_NOMES.some(([c])=>c===k))numeros.add(n);
 }
 return numeros.size?{numeros:[...numeros].sort(),temu}:null;
}
function pvAtualizarAviso(d,temu){
 const por=d.por_plataforma&&typeof d.por_plataforma==='object'?d.por_plataforma:{},n=Number(d.pedidos)||0;
 const partes=PV_ATUALIZAR_NOMES.filter(([k])=>Number(por[k])>0).map(([k,nome])=>`${nome} ${qty(Number(por[k]))}`);
 return `Consultando as plataformas ${n===1?'do pedido':`dos ${qty(n)} pedidos`} desta página${partes.length?` (${partes.join(', ')})`:''}. Leva de 30 segundos a 2 minutos; a lista continua de pé enquanto isso.${temu?' A Temu fica fora: use o Atualizar status do pedido.':''}`;
}
const pvAtualizarDesenhar=()=>{if(pvOnList())pvRender();};
async function pvAtualizarLote(lote){
 if(pvAtualizando)return;
 const atual=pvAtualizando={job:'',desde:Date.now(),timer:0};pvAtualizarDesenhar();
 let r=null,d=null;
 try{r=await fetch('/api/pedidos-venda/atualizar-status',{method:'POST',credentials:'same-origin',headers:{'Content-Type':'application/json',Accept:'application/json'},body:JSON.stringify({numeros:lote.numeros})});d=await r.json().catch(()=>null);}
 catch(_){r=null;d=null;}
 if(pvAtualizando!==atual)return;
 if(r?.status===409){pvAtualizando=null;pvAtualizarDesenhar();message(PV_ATUALIZAR_JA);return;}
 // Falha ao pedir (qualquer erro) ou nenhum pedido da página passou: sem aviso, volta ao "Atualizar".
 if(!r?.ok||!d||typeof d!=='object'||!d.job_id){pvAtualizando=null;pvAtualizarDesenhar();return;}
 atual.job=String(d.job_id);
 message(pvAtualizarAviso(d,lote.temu));
 atual.timer=setTimeout(()=>pvAtualizarAcompanhar(atual),PV_ATUALIZAR_ESPERA);
}
async function pvAtualizarAcompanhar(atual){
 if(pvAtualizando!==atual)return;
 if(!pvOnList()){pvAtualizando=null;return;}
 let d=null;
 try{const r=await fetch(`/api/pedidos-venda/atualizar-status/${encodeURIComponent(atual.job)}`,{credentials:'same-origin',headers:{Accept:'application/json'}});d=r.ok?await r.json().catch(()=>null):null;}
 catch(_){d=null;}
 if(pvAtualizando!==atual)return;
 if(!pvOnList()){pvAtualizando=null;return;}
 const st=d&&typeof d==='object'?String(d.status||''):'',resumo=d?.resumo&&typeof d.resumo==='object'?d.resumo:null;
 if(st==='complete'&&resumo){pvAtualizarFim(resumo);return;}
 if(!['queued','deferred','in_progress'].includes(st)||Date.now()-atual.desde>=PV_ATUALIZAR_LIMITE){pvAtualizarFim(null);return;}
 atual.timer=setTimeout(()=>pvAtualizarAcompanhar(atual),PV_ATUALIZAR_ESPERA);
}
// O fim (resumo do servidor) ou a falha do acompanhamento (null): a lista é relida e o aviso diz o que houve.
function pvAtualizarFim(resumo){
 pvAtualizando=null;
 document.getElementById('refresh')?.click();
 pvAtualizarDesenhar();
 if(!resumo){message(PV_ATUALIZAR_SEM_FIM,true);return;}
 if(resumo.pulado_ja_rodando){message(PV_ATUALIZAR_JA);return;}
 if(pvPainel&&(pvPainel.tipo==='status'||pvPainel.tipo==='envio')&&typeof pvLerStatus==='function')pvLerStatus(pvPainel);
 const n=Number(resumo.conferidos)||0,m=Number(resumo.mudaram)||0;
 message(`${plural(n,'pedido conferido','pedidos conferidos')}, ${m===1?'1 mudou':`${qty(m)} mudaram`}`);
}

// ─── Excel (contrato §7.2) ───────────────────────────────────────────────────────────────────────
// Os marcados ou, sem marcados, a lista filtrada; as colunas do Layout na ordem da tela (Pedido
// marketplace sempre). Centro de custo, condições e chamado vão do navegador (lidos no DaVinci).
async function pvExcel(){
 if(pvExcelBusy)return;
 const cols=['pedido_marketplace',...pvVisible().map(c=>c.key).filter(k=>!PV_SO_NA_TELA.has(k))];
 pvExcelBusy=true;pvRender();
 try{
  if(PV_RULE_COLUMNS.some(k=>cols.includes(k))||pvNeedsRulesForList()){
   if(!await pvRulesEnsure())throw new Error('Não foi possível ler o centro de custo e as condições agora.');
  }
  if(cols.includes('chamado')||pvNeedsChamadosForList()){
   if(!await pvChamadosEnsure())throw new Error('Não foi possível ler os chamados agora.');
  }
  // M-913: a planilha da lista filtrada espera os números desses filtros, como a lista; com pedidos marcados, não.
  if(!pvPicks.size){const erro=await pvTodosProntos();if(erro)throw new Error(erro);}
  // 03/12/2026: com a Logística ou o Envio marcados, a planilha da lista filtrada só sai com a leitura deles em
  // dia (sem ela os números iriam vazios e a planilha sairia sem pedido nenhum, como a lista já avisa). Com
  // pedidos marcados não trava: o ERP monta a planilha só com eles e os filtros não contam.
  if(!pvPicks.size&&(pvLogistica.size||pvEnvio.size)){
   if(pvUrg.state==='erro')throw new Error('Não foi possível ler os pedidos da Logística agora.');
   if(pvUrg.lendo||pvUrg.state!=='ok')throw new Error('Lendo os pedidos da Logística; tente de novo em instantes.');
  }
  // M-817: com o Corte ligado, a planilha da lista filtrada também só sai com a leitura dele em dia.
  if(!pvPicks.size&&typeof pvCorteLigado==='function'&&pvCorteLigado()&&!pvPorEnvio()){
   if(pvCorte.state==='erro')throw new Error(PV_CORTE_ERRO);
   if(!pvCorteVale()){if(!pvCorte.lendo)pvCorteEnsure({force:true});throw new Error('Lendo o Corte; tente de novo em instantes.');}
  }
  // 11/12/2026: com a Data no dia do envio a planilha sai com os mesmos pedidos da lista (os enviados no período,
  // lidos agora); com pedidos marcados os filtros não contam e nada é lido.
  const body=await pvEnvioResolver({...pvBody({contar:false}),colunas:cols},{semLer:pvPicks.size>0});
  if(pvPicks.size)body.marcados=[...pvPicks.values()];
  const porSku={};
  if(cols.includes('categoria_venda'))porSku.categoria_venda=pvPorSku('categoria_venda');
  if(cols.includes('centro_custo'))porSku.centro_custo=pvPorSku('centro');
  if(cols.includes('produtos_condicoes'))porSku.condicoes=pvPorSku('condicoes');
  if(Object.keys(porSku).length)body.por_sku=porSku;
  if(cols.includes('chamado'))body.chamados=pvChamadosPorNumero();
  // M-696: o Reembolso de todos os pedidos com valor (o ERP põe o número na linha de cada um; sem valor, célula vazia).
  if(cols.includes('reembolso')){const valores=await pvReembolsosTodos();if(Object.keys(valores).length)body.reembolsos=valores;}
  const r=await storePost('/api/erp-local/store-sales/excel',body);
  if(!r.ok){const d=await r.json().catch(()=>null);throw new Error(pvReplyText(d,'Não foi possível montar a planilha.'));}
  await downloadBlob(r,'pedidos.xlsx'); // M-693: a tela é "Pedidos" (era pedidos-de-venda.xlsx)
  message(pvPicks.size?`Planilha com ${plural(pvPicks.size,'pedido marcado','pedidos marcados')} baixada.`:`Planilha com ${plural(Number(storeSales?.total||0),'pedido','pedidos')} baixada.`);
 }catch(e){message(e?.message||'Não foi possível montar a planilha.',true);}
 finally{pvExcelBusy=false;if(pvOnList())pvRender();}
}

// ─── Imprimir a etiqueta guardada no sistema (08/12/2026), como no Controle de Estoque ───────────────
// As rotas são as de lá: a etiqueta sai com as notas e a declaração, a 1ª impressão fica carimbada e quem
// tem equipe só imprime pedido das contas dela. Uma etiqueta abre numa aba pelo botão da coluna "Imprimir
// etiqueta" (abrir é imprimir); as dos marcados saem juntas num PDF baixado, na ordem da lista.
const PV_IMPRIMIR='Abrir a etiqueta pronta para impressão';
const PV_IMPRIMIR_RESTRITA='Etiqueta restrita: o pedido tem item de outro armazém ou de outra equipe. Quem imprime é o responsável pelo pacote inteiro.';
// 11/12/2026 (Eduardo: "quando o pedido estiver em aguardando cancelamento, não pode aparecer para imprimir etiqueta"):
// o pedido em Aguardando cancelamento (83955) ou Cancelado (12) não imprime, para ninguém. A situação vem da leitura
// da expedição (`nao_imprime`: a do DaVinci, a mesma das rotas de impressão, que recusam com 409) ou da linha da lista.
const PV_IMPRIMIR_CANCELAMENTO='Pedido cancelado ou aguardando cancelamento: a etiqueta não pode ser impressa.';
const PV_SEM_IMPRESSAO={83955:'Aguardando cancelamento',12:'Cancelado'};
const pvSemImpressao=(x,s)=>String(x?.nao_imprime?.nome||(s?PV_SEM_IMPRESSAO[String(s.bling_situation)]:'')||'');
const pvVendaDoNumero=n=>(storeSales?.items||[]).find(v=>String(v.bling_number||'')===n)||null;
// M-1046 (17/12/2026, Prévia 185): o pedido nos avisos de imprimir é o nome da plataforma + o nº NA PLATAFORMA
// ("Shopee 2612162AWPSD54"). O nº para a pessoa: a venda à vista; senão o marcado de outra página (pvPicks).
// As chaves (o POST {pedidos}, lido[n], data-pv-imprimir, pvEtiquetaUrl, pvPicks, pvPickPedido) seguem com o nº de hoje.
function pvPedidoRotulo(numero){
 const b=String(numero||''),s=pvVendaDoNumero(b);if(s)return pvPedidoTexto(s)||b;
 for(const [k,x] of pvPickPedido)if(x===b){const v=pvPicks.get(k),n=String(v?.number||'').trim();if(!n||n===b)return b;const nome=nomePlataforma(v.channel)||'';return nome?`${nome} ${n}`:n;}
 return b;
}
// "Shopee 2612162AWPSD54 (Aguardando cancelamento) e ML 2000016301250687 (Cancelado)".
const pvListaSemImpressao=(ns,lido)=>{const l=ns.map(n=>`${pvPedidoRotulo(n)} (${pvSemImpressao(lido[n],pvVendaDoNumero(n))})`);return l.length<2?l.join(''):`${l.slice(0,-1).join(', ')} e ${l.at(-1)}`;};
const PV_IMPRIMIR_CAIXA='Saem 3 páginas: etiqueta, NF de 1% (vai com a etiqueta) e NF de 100% — a última vai DENTRO DA CAIXA';
// Os desenhos do botão (os mesmos de lá: a impressora e, com a nota da caixa, a caixinha).
const pvIcone12=(paths,extra='')=>`<svg viewBox="0 0 24 24" width="12" height="12" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"${extra}>${paths}</svg>`;
// As setas do cabeçalho que ordena (Data e Número).
const PV_SETA_BAIXO=pvIcone12('<path d="M12 5v14"/><path d="m19 12-7 7-7-7"/>'),PV_SETA_CIMA=pvIcone12('<path d="M12 19V5"/><path d="m5 12 7-7 7 7"/>');
const PV_IMPRESSORA=pvIcone12('<path d="M6 18H4a2 2 0 0 1-2-2v-5a2 2 0 0 1 2-2h16a2 2 0 0 1 2 2v5a2 2 0 0 1-2 2h-2"/><path d="M6 9V3a1 1 0 0 1 1-1h10a1 1 0 0 1 1 1v6"/><rect x="6" y="14" width="12" height="8" rx="1"/>');
const PV_CAIXA=pvIcone12('<path d="M11 21.73a2 2 0 0 0 2 0l7-4A2 2 0 0 0 21 16V8a2 2 0 0 0-1-1.73l-7-4a2 2 0 0 0-2 0l-7 4A2 2 0 0 0 3 8v8a2 2 0 0 0 1 1.73z"/><path d="M12 22V12"/><path d="m3.3 7 8.7 5 8.7-5"/><path d="m7.5 4.27 9 5.15"/>',' data-pv-nf-caixa');
const PV_ETQ_NENHUMA='Nenhum dos pedidos marcados tem etiqueta pronta ainda. A etiqueta chega sozinha em até ~1 h; se continuar sem, avise o responsável.';
const PV_ETQ_MAX=200;
const pvEtiquetaUrl=numero=>`/api/estoque/pedidos/${encodeURIComponent(numero)}/etiqueta`;
// Pedido que sai de mais de um armazém: a mesma confirmação de lá antes de imprimir.
// M-1046: quem chama passa o nº de hoje; a frase leva o nome da plataforma + o nº (pvPedidoRotulo).
function pvCompartilhado(pedidos){
 pedidos=pedidos.map(pvPedidoRotulo);
 const frase=pedidos.length===1?`O pedido ${pedidos[0]} sai de mais de um armazém.`:`Os pedidos ${pedidos.join(', ')} saem de mais de um armazém.`;
 return fxConfirmar('Atenção: estoque compartilhado',[frase,'Parte dos itens da declaração está em outro armazém.','Fale com o responsável do outro estoque antes de despachar, para o pedido sair completo.'],'Imprimir mesmo assim');
}
function pvImprimir(e,link){
 const numero=link.dataset.pvImprimir;
 if(!pvExp.pedidos[numero]?.compartilhado){pvExpReler();return;}
 e.preventDefault();
 pvCompartilhado([numero]).then(ok=>{if(!ok)return;window.open(link.href,'_blank','noopener');pvExpReler();});
}
let pvEtqBusy='';
function pvEtiquetasBotoes(){
 const n=pvPicks.size;if(!n)return '';
 const off=pvEtqBusy?' disabled':'';
 return `<button type="button" class="catalog-bar-button" data-pv-etiquetas="etiquetas"${off} title="Juntar num PDF as etiquetas prontas dos pedidos marcados, na ordem da lista">${pvEtqBusy==='etiquetas'?'Gerando…':`Imprimir selecionadas (${n})`}</button><button type="button" class="catalog-bar-button" data-pv-etiquetas="relatorio"${off} title="As etiquetas dos marcados e, nas últimas páginas, o relatório de conferência">${pvEtqBusy==='relatorio'?'Gerando…':'Etiquetas + relatório'}</button>`;
}
// Só o endereço do próprio DaVinci; o servidor manda como anexo, então a tela fica onde está.
function pvBaixarEtiquetas(url){
 if(!/^\/api\/estoque\/pedidos\/etiquetas\/baixar\/[\w-]+$/.test(String(url||'')))return false;
 const a=document.createElement('a');a.href=url;a.download='';document.body.append(a);a.click();a.remove();
 return true;
}
async function pvImprimirLote(qual){
 if(pvEtqBusy||!pvPicks.size)return;
 // Na ordem da lista à vista; os marcados de outras páginas depois, na ordem em que foram marcados.
 const naTela=(storeSales?.items||[]).map(pvSaleKey).filter(k=>pvPicks.has(k)),marcados=pvPicks.size;
 const numeros=[...new Set([...naTela,...pvPicks.keys()].map(k=>pvPickPedido.get(k)||'').filter(n=>/^\d{1,20}$/.test(n)))];
 if(!numeros.length){message(PV_ETQ_NENHUMA,true);return;}
 if(numeros.length>PV_ETQ_MAX){message(`Marque até ${PV_ETQ_MAX} pedidos por vez para imprimir.`,true);return;}
 pvEtqBusy=qual;pvRender();
 try{
  // O que o sistema tem de cada marcado agora (os de outras páginas e com as colunas desligadas também).
  let lido;try{lido=(await davinciPost('/api/pedidos-venda/expedicao',{numeros})).pedidos||{};}catch(err){message(err?.message||'Sem resposta do DaVinci. Tente de novo.',true);return;}
  // 11/12/2026: os em Aguardando cancelamento ou Cancelado ficam de fora (o servidor recusaria o lote inteiro).
  const semImpressao=numeros.filter(n=>lido[n]?.etiqueta_em&&pvSemImpressao(lido[n],pvVendaDoNumero(n)));
  const prontos=numeros.filter(n=>lido[n]?.etiqueta_em&&!lido[n].restrita&&!semImpressao.includes(n));
  const listaSem=semImpressao.length?pvListaSemImpressao(semImpressao,lido):'',naoImprime=semImpressao.length===1?'não imprime':'não imprimem';
  // Só desses: nada sai; a lista é lida de novo (o botão dá lugar à situação, se ainda estava lá).
  if(!prontos.length){message(listaSem?`Nada foi impresso: ${listaSem} ${naoImprime} etiqueta.`:PV_ETQ_NENHUMA,true);if(listaSem)pvExpReler(0);return;}
  // Imprimir de novo pode (a etiqueta rasga), mas avisa, para não duplicar sem querer.
  const impressas=prontos.filter(n=>lido[n].impressa_em);
  if(impressas.length&&!await fxConfirmar('Imprimir de novo?',[`${plural(impressas.length,'etiqueta já foi impressa','etiquetas já foram impressas')} (${impressas.map(pvPedidoRotulo).join(', ')}).`],'Imprimir de novo'))return;
  const divididos=prontos.filter(n=>lido[n].compartilhado);
  if(divididos.length&&!await pvCompartilhado(divididos))return;
  let r;try{r=await fetch('/api/estoque/pedidos/etiquetas',{method:'POST',credentials:'same-origin',headers:{'Content-Type':'application/json'},body:JSON.stringify({pedidos:prontos,incluir_relatorio:qual==='relatorio',guardar:true})});}catch(_){message('Sem resposta do DaVinci. Tente de novo.',true);return;}
  if(r.status===404){message(PV_ETQ_NENHUMA,true);return;}
  if(!r.ok){
   const det=(await r.json().catch(()=>null))?.detail;
   // 409: algum mudou para Aguardando cancelamento ou Cancelado depois da leitura. M-1046: com as situações
   // ({pedido, nome}) a frase é montada aqui, com o nome da plataforma + o nº; sem elas, a do servidor.
   const situacoes=Array.isArray(det?.situacoes)&&det.situacoes.length?det.situacoes:null;
   message(r.status===409&&situacoes?`Nada foi impresso. Pedido cancelado ou aguardando cancelamento não imprime etiqueta: ${situacoes.map(x=>`${pvPedidoRotulo(x.pedido)} (${x.nome})`).join(', ')}. Tire da seleção e imprima de novo.`:r.status===409&&det?.message?String(det.message):r.status===403&&det?.code==='pedido_de_outra_equipe'?`Pedido de conta de outra equipe entre os marcados: ${(det.pedidos||[]).map(pvPedidoRotulo).join(', ')}. Nada foi impresso.`:r.status===403?'Sem permissão para imprimir etiquetas.':'Não foi possível gerar o PDF das etiquetas.',true);
   if(r.status===409)pvExpReler(0);
   return;
  }
  // 16/12/2026: o PDF vem por um endereço do servidor; o montado na página o Safari do armazém não baixava.
  const pronto=await r.json().catch(()=>null);
  if(!pvBaixarEtiquetas(pronto?.baixar)){message('Não foi possível gerar o PDF das etiquetas.',true);return;}
  const total=Number(pronto.total)||prontos.length,fora=marcados-total-semImpressao.length;
  pvPicksClear();
  const foraSem=listaSem?` ${semImpressao.length===1?'Ficou':'Ficaram'} de fora ${listaSem}, que ${naoImprime} etiqueta.`:'';
  message(`${plural(total,'etiqueta','etiquetas')} no PDF baixado.${foraSem}${fora>0?` ${plural(fora,'marcado ficou','marcados ficaram')} de fora, sem etiqueta pronta.`:''}`);
  pvExpReler(0);
 }finally{pvEtqBusy='';if(pvOnList())pvRender();}
}

// ─── Etiqueta "Disponível" e selo "Ler na conta" ─────────────────────────────────────────────────
const pvSaleOf=key=>(storeSales?.items||[]).find(s=>pvSaleKey(s)===key)||null;
async function pvEtiqueta(key){
 const s=pvSaleOf(key);if(!s)return;
 let r;try{r=await storePost('/api/erp-local/store-sales/labels',{items:[{channel:s.channel,store:s.store_id,number:s.number}]});}catch(_){message('Sem resposta do ERP. Tente de novo.',true);return;}
 if(!r.ok){const d=await r.json().catch(()=>null);message(d?.code==='consulta'?PV_LABELS_OFF:pvReplyText(d,'Etiqueta indisponível.'),true);return;}
 if(Number(r.headers?.get?.('X-Labels-Missing')||0)){message('Etiqueta ainda não disponível na conta.',true);return;}
 await downloadBlob(r,'etiqueta.pdf');message('Etiqueta baixada.');
}

// ─── Eventos ─────────────────────────────────────────────────────────────────────────────────────
// M-693: as subabas valem nas duas vistas (o clique da lista, logo abaixo, só age na Pedidos).
document.addEventListener('click',e=>{const aba=e.target.closest('[data-pv-subaba]');if(aba&&pvNaTela())pvTrocarSubaba(aba.dataset.pvSubaba);});
// M-693: o DaVinci guarda a tela carregada enquanto a pessoa anda pelo menu dele; quando ela entra de novo em
// Pedidos pelo menu, a moldura (components/ErpTelas.vue) avisa e a tela volta para a subaba de entrada (M-792: o
// Gerente, ou a 1ª que a pessoa vê). Só a mensagem do próprio site, vinda da janela em volta.
window.addEventListener('message',e=>{
 if(e.origin!==location.origin||e.source!==window.parent||window.parent===window||e.data?.tipo!=='erp-entrou-pedidos'||!pvSubaba||pvSubaba===pvSubabaDeEntrada())return;
 // 14/12/2026: com um envio por salvar no painel (a pessoa foi copiar algo em outra tela), a volta não tira dali.
 if(typeof pmePendente==='function'&&pmePendente())return;
 pvSubabaDoMenu();if(pvNaTela())pvRender();
});
// M-751: a célula Reembolso abre a janela do pedido; depois de Incluir ou Estornar, a soma da página é lida de novo.
// O "+ Reembolso" da barra pede o número e abre a mesma janela.
document.addEventListener('click',e=>{
 const abrir=e.target.closest?.('[data-pv-reembolso-abrir]'),incluir=e.target.closest?.('[data-pv-reembolso-incluir]');
 if(!(abrir||incluir)||!pvOnList()||typeof prPedidoAbrir!=='function')return;
 e.preventDefault();e.stopPropagation();
 const reler=()=>{pvReemb={...pvReemb,key:''};if(pvShown('reembolso'))pvReembolsoEnsure();pvTodosVelho('reembolso');};
 if(abrir)prPedidoAbrir(abrir.dataset.pvReembolsoAbrir,reler);else prIncluirAbrir(reler);
},true);
// M-752: o endereço antigo /reembolso do DaVinci abre o Pedidos já na subaba Reembolsos (components/ErpTelas.vue
// manda {tipo:'erp-abrir-subaba'} para a tela carregada, ou ?subaba=reembolsos na primeira carga).
// M-792: outro ?subaba= (ou o Reembolsos de quem não o tem) abre direto na Pedidos, como até hoje (a entrada da tela
// passou a ser o Gerente).
function pvAbrirSubaba(nome){
 if(!nome)return;
 page='orders';salesView='store';storeSaleDetail=null;
 if(nome==='reembolsos'&&pvSubabaReembolsos()){pvSubaba='reembolsos';pvMenu='';prEntrar();if(typeof pvPainelFechar==='function')pvPainelFechar();}
 else pvSubabaPedidos();
 try{const q=new URLSearchParams(location.search);if(q.has('subaba')){q.delete('subaba');const qs=q.toString();history.replaceState(history.state,'',`${location.pathname}${qs?'?'+qs:''}#orders/store`);}}catch(_){}
 if(pvConsulta())pvConsultaDesenhar();else if(typeof state!=='undefined'&&state)render(); // 11/12: as equipes de venda, no de consulta
}
window.addEventListener('message',e=>{
 if(e.origin!==location.origin||e.source!==window.parent||window.parent===window||e.data?.tipo!=='erp-abrir-subaba')return;
 pvAbrirSubaba(String(e.data.subaba||''));
});
document.addEventListener('DOMContentLoaded',()=>{const nome=new URLSearchParams(location.search).get('subaba');if(nome)erpNivelDecidido.then(()=>pvAbrirSubaba(nome));});
document.addEventListener('click',e=>{
 if(!pvOnList())return;
 // Clique fora fecha o menu aberto (sem redesenhar: o clique segue para onde foi).
 if(pvMenu&&!e.target.closest('[data-pv-menu-wrap]'))pvMenuClose();
 const menu=e.target.closest('[data-pv-menu]');
 if(menu){
  const key=menu.dataset.pvMenu;
  if(pvMenu===key)pvMenu='';else{pvMenu=key;if(key==='layout'||key==='filtros')pvLayoutOpen=new Set();if(key==='conta')pvContaBusca='';}
  pvRender();
  if(pvMenu==='conta')document.querySelector('[data-pv-contas-q]')?.focus();
  return;
 }
 const all=e.target.closest('[data-pv-all],[data-pv-none]');
 if(all){
  const key=all.dataset.pvAll||all.dataset.pvNone,on=all.matches('[data-pv-all]'),checked=new Set(pvBarChecked(key));
  const values=(key==='conta'?pvContaOptions():pvOptions(key)).map(([v])=>v);
  for(const v of values)if(on)checked.add(v);else checked.delete(v);
  pvBarSet(key,checked);if(key==='situacao'){pvLogistica=new Set();pvFlexGrupos=new Set();}pvChanged();return;
 }
 if(e.target.closest('[data-pv-data-clear]')){pvDataAtalho='';pvDataDe='';pvDataAte='';pvChanged();return;}
 const columns=e.target.closest('[data-pv-layout-all],[data-pv-layout-none]');
 if(columns){pvColumnSet(pvColumns.filter(c=>pvColunaAberta(c.key)).map(c=>c.key),columns.matches('[data-pv-layout-all]'));pvRender();return;}
 const filter=e.target.closest('[data-pv-layout-filter]');
 if(filter){const key=filter.dataset.pvLayoutFilter;if(pvLayoutOpen.has(key))pvLayoutOpen.delete(key);else pvLayoutOpen.add(key);pvRender();return;}
 const lall=e.target.closest('[data-pv-lall],[data-pv-lnone]');
 if(lall){
  const key=lall.dataset.pvLall||lall.dataset.pvLnone,on=lall.matches('[data-pv-lall]');
  // Logística: Marcar todas SOMA os grupos lidos às marcadas (sem a leitura, não mexe: a lista segue
  // avisando); Limpar desliga sempre, mesmo com a leitura fora do ar.
  if(key==='logistica')pvLogistica=on?new Set([...pvLogistica,...pvUrg.grupos.map(g=>g.chave)]):new Set();
  // M-912: no Total e na Previsão de entrega o Limpar desliga o filtro (o valor; as datas, com tudo marcado).
  else if(key==='total'){clearTimeout(pvTotalDigitando);pvTotal={...pvTotal,texto:''};pvTotalMudou();return;}
  else if(key==='previsao_entrega'){pvOff[key]=new Set();if(!on)pvPrevisao={de:'',ate:''};}
  else if(PV_LAYOUT_SKUS.includes(key)){const picked=new Set(pvSkuPick[key]);if(on)for(const i of pvSkuOptions(key).items)picked.add(i.sku);else picked.clear();pvSkuPick[key]=picked;}
  else pvOff[key]=on?new Set():new Set(pvOptions(key).map(([v])=>v));
  pvChanged();return;
 }
 const step=e.target.closest('[data-pv-page]');
 if(step){if(step.disabled)return;storeSalesOffset=Math.max(0,storeSalesOffset+PV_PAGE*Number(step.dataset.pvPage));pvChanged({keepPage:true});return;}
 if(e.target.closest('[data-pv-excel]')){pvExcel();return;}
 if(e.target.closest('[data-pv-refresh]')){
  pvNf={...pvNf,gen:pvNf.gen+1};if(typeof pvCorteReler==='function')pvCorteReler();
  if(pvConsulta()){pvConsultaReler(true);return;}
  // M-1096: os pedidos da página à vista, lidos antes de a lista ser relida; o lote só sai se nenhum estiver rodando.
  const lote=pvAtualizando?null:pvAtualizarLoteDaPagina();
  document.getElementById('refresh')?.click();
  if(lote)pvAtualizarLote(lote);
  return;
 }
 if(e.target.closest('[data-pv-picks-clear]')){pvPicksClear();pvRender();return;}
 if(e.target.closest('[data-pv-retry]')){pvRetry();return;}
 const label=e.target.closest('[data-pv-label]');if(label){pvEtiqueta(label.dataset.pvLabel);return;}
 const ordenar=e.target.closest('[data-pv-ordenar]');if(ordenar){pvOrdenar(ordenar.dataset.pvOrdenar);return;}
 const imprimir=e.target.closest('[data-pv-imprimir]');if(imprimir){pvImprimir(e,imprimir);return;}
 const lote=e.target.closest('[data-pv-etiquetas]');if(lote){pvImprimirLote(lote.dataset.pvEtiquetas);return;}
});
document.addEventListener('change',e=>{
 if(!pvOnList())return;
 const option=e.target.closest('[data-pv-option]');
 if(option){const key=option.dataset.pvOption,checked=new Set(pvBarChecked(key));if(option.checked)checked.add(option.value);else checked.delete(option.value);pvBarSet(key,checked);if(key==='situacao'){pvLogistica=new Set();pvFlexGrupos=new Set();}pvChanged();return;}
 const column=e.target.closest('[data-pv-column]');
 if(column){pvColumnSet([column.dataset.pvColumn],column.checked);pvRender();return;}
 // M-786: a caixinha do grupo marca ou desmarca todas as colunas dele (as abertas para a pessoa).
 const grupo=e.target.closest('[data-pv-grupo]');
 if(grupo){pvColumnSet(pvColumns.filter(c=>c.grupo===grupo.dataset.pvGrupo&&pvColunaAberta(c.key)).map(c=>c.key),grupo.checked);pvRender();return;}
 const value=e.target.closest('[data-pv-lvalue]');
 if(value&&value.dataset.pvLvalue==='logistica'){const checked=new Set(pvLogistica);if(value.checked)checked.add(value.value);else checked.delete(value.value);pvLogistica=checked;pvChanged();return;}
 if(value){const key=value.dataset.pvLvalue,off=new Set(pvOff[key]);if(value.checked)off.delete(value.value);else off.add(value.value);pvOff[key]=off;pvChanged();return;}
 // M-912: a bolinha do Total e o De/Até da Previsão de entrega.
 const totalOp=e.target.closest('[data-pv-total-op]');
 if(totalOp){if(totalOp.checked){clearTimeout(pvTotalDigitando);pvTotal={...pvTotal,op:totalOp.dataset.pvTotalOp};pvTotalMudou();}return;}
 const previsao=e.target.closest('[data-pv-previsao]');
 if(previsao){if(previsao!==pvDataTecla)pvDataAplicar(previsao);return;}
 const sku=e.target.closest('[data-pv-skuopt]');
 if(sku){const key=sku.dataset.pvSkuopt,picked=new Set(pvSkuPick[key]);if(sku.checked)picked.add(sku.value);else picked.delete(sku.value);pvSkuPick[key]=picked;pvChanged();return;}
 // 11/12/2026: o dia que a Data filtra (compra ou envio); sem De nem Até o corpo não muda e nada é lido.
 const por=e.target.closest('[data-pv-data-por]');
 if(por){if(por.checked){pvDataPor=por.dataset.pvDataPor==='envio'?'envio':'compra';pvChanged();}return;}
 // M-257 (02/12/2026): marcar um atalho da Data troca o outro e o que estiver em De e Até; desmarcar
 // esvazia os dois, como o Limpar. Um clique, uma leitura. Mexer em De ou Até desmarca o atalho.
 const atalho=e.target.closest('[data-pv-data-atalho]');
 if(atalho){const p=atalho.checked?periodoDoAtalho(atalho.dataset.pvDataAtalho):null;pvDataAtalho=p?atalho.dataset.pvDataAtalho:'';pvDataDe=p?.de||'';pvDataAte=p?.ate||'';pvChanged();return;}
 const date=e.target.closest('[data-pv-data]');
 if(date){if(date!==pvDataTecla)pvDataAplicar(date);return;}
 const pick=e.target.closest('[data-pv-pick]');
 if(pick){const key=pick.dataset.pvPick;pvPick(key,pvSaleOf(key),pick.checked);pvRender();return;}
 if(e.target.matches('[data-pv-pick-all]')){for(const s of storeSales?.items||[])pvPick(pvSaleKey(s),s,e.target.checked);pvRender();}
});
// Data digitada no De e Até (da Data e da Previsão de entrega): o navegador avisa a cada número, com a data pela metade
// (o ano 2026 passa por 0002, 0020 e 0202), e desenhar a tela no meio perdia o resto do que a pessoa digitava. Pelo
// teclado, a data vale 0,7 s depois da última tecla, no Enter ou ao sair do campo; pelo calendário, na hora.
const PV_DATA_MS=700;
let pvDataTecla=null,pvDataEspera=0,pvDataMudou=false; // o campo em que se digita; a espera; mudou sem a lista saber
const pvDataCampo=t=>t?.closest?.('[data-pv-data],[data-pv-previsao]')||null;
const pvDataGuardada=c=>c.dataset.pvPrevisao?pvPrevisao[c.dataset.pvPrevisao]:c.dataset.pvData==='de'?pvDataDe:pvDataAte;
// Pela metade: falta o dia, o mês ou o ano (o campo diz que não lê), ou o ano ainda não tem os quatro números.
const pvDataMetade=c=>c.value?c.value.length!==10||c.value<'2000':!!c.validity?.badInput;
// Guarda a data inteira do campo, sem ler a lista; a pela metade não vale.
function pvDataGuardar(c){
 clearTimeout(pvDataEspera);if(c===pvDataTecla)pvDataTecla=null;
 // Mexer no De ou no Até solta o atalho da Data, também quando a data fica a mesma (M-257).
 if(pvDataMetade(c)||c.value===pvDataGuardada(c)&&!(c.dataset.pvData&&pvDataAtalho))return;
 if(c.dataset.pvPrevisao)pvPrevisao={...pvPrevisao,[c.dataset.pvPrevisao]:c.value};
 else{pvDataAtalho='';if(c.dataset.pvData==='de')pvDataDe=c.value;else pvDataAte=c.value;}
 pvDataMudou=true;
}
function pvDataLer(){if(pvDataMudou){pvDataMudou=false;pvChanged();}}
function pvDataAplicar(c){if(pvDataTecla&&pvDataTecla!==c)pvDataGuardar(pvDataTecla);pvDataGuardar(c);pvDataLer();}
// Ainda pela metade quando a espera acaba: a próxima tecla, ou a saída do campo, resolve.
const pvDataDaqui=(c,ms)=>{clearTimeout(pvDataEspera);pvDataEspera=setTimeout(()=>{if(pvDataTecla===c&&!pvDataMetade(c))pvDataAplicar(c);},ms);};
document.addEventListener('keydown',e=>{
 const c=pvDataCampo(e.target);if(!c||!pvOnList())return;
 if(e.key==='Enter'){if(pvDataTecla===c&&!pvDataMetade(c))pvDataAplicar(c);return;}
 if(!/^\d$/.test(e.key)&&!['Backspace','Delete','ArrowUp','ArrowDown'].includes(e.key))return;
 if(pvDataTecla&&pvDataTecla!==c)pvDataGuardar(pvDataTecla); // do De para o Até sem esperar: o De fica guardado
 pvDataTecla=c;pvDataDaqui(c,PV_DATA_MS);
});
// Ao sair do campo: a data pela metade volta à de antes; a inteira vale logo depois do clique que tirou a pessoa dali
// (desenhar antes dele trocaria o botão embaixo do mouse).
document.addEventListener('focusout',e=>{
 const c=pvDataCampo(e.target);if(!c||pvDataTecla!==c)return;
 if(!pvDataMetade(c)){pvDataDaqui(c,200);return;}
 clearTimeout(pvDataEspera);pvDataTecla=null;c.value=pvDataGuardada(c);if(pvDataMudou)setTimeout(pvDataLer,200);
});
// Um clique em outro lugar com a data digitada à espera: guarda antes, e o clique (Limpar, uma caixinha) age sobre ela.
document.addEventListener('click',e=>{
 if(!pvDataTecla||pvDataCampo(e.target)===pvDataTecla)return;
 pvDataGuardar(pvDataTecla);if(pvDataMudou)setTimeout(pvDataLer,0);
},true);
// Busca enquanto digita (250 ms depois da última tecla), como no Produtos 2; Enter vale na hora.
let pvTyping=0;
// M-912: o valor do Total vale 250 ms depois da última tecla, como a busca; o texto fica guardado na hora (um desenho no
// meio da digitação não o apaga).
let pvTotalDigitando=0;
document.addEventListener('input',e=>{
 const t=e.target;if(!t?.matches||!pvOnList())return;
 if(t.matches(PV_QUERY_BOX)){clearTimeout(pvTyping);const value=t.value;pvTyping=setTimeout(()=>{if(storeSalesQuery!==value){storeSalesQuery=value;pvChanged();}},250);return;}
 if(t.matches('[data-pv-total-valor]')){pvTotal={...pvTotal,texto:t.value};clearTimeout(pvTotalDigitando);pvTotalDigitando=setTimeout(pvTotalMudou,250);return;}
 if(t.matches('[data-pv-contas-q]')){pvContaBusca=t.value;pvRender();return;}
 if(t.matches('[data-pv-skuq]')){pvSkuQuery[t.dataset.pvSkuq]=t.value;pvRender();}
});
document.addEventListener('submit',e=>{
 if(!e.target.matches?.('form[data-pv-bar]'))return;
 e.preventDefault();clearTimeout(pvTyping);
 const value=e.target.querySelector('[name=query]')?.value??'';
 if(storeSalesQuery!==value){storeSalesQuery=value;pvChanged();}
});
// Esc: com um menu da barra aberto, fecha o menu; senão, a caixa "Trocar por" e depois o painel
// (pedidos2-paineis.js).
document.addEventListener('keydown',e=>{
 if(page!=='orders')return;
 if(e.key==='Escape'){
  if(pvMenu){const key=pvMenu;pvMenuClose();document.querySelector(`[data-pv-menu="${key}"]`)?.focus();return;}
  if(typeof pvPainelEsc==='function')pvPainelEsc();
  return;
 }
 if(e.key==='Enter'&&e.target.matches?.('[data-pv-menu-box] input'))e.preventDefault();
});
