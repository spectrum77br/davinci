// M-258 (dono, 02/12/2026: "Cada tag vai poder ver apenas a sua movimentação"): quem entra nesta tela
// e até onde. Dois níveis, decididos pelo DaVinci (services/erp_acesso.nivel), o mesmo do portão:
//   completo      → o ERP inteiro, como sempre (o /me traz erp: true);
//   movimentacao  → só a aba Movimentação do Estoque, com os produtos das tags da pessoa (o /me traz
//                   erp_movimentacao: true; quem não é administrador, com Controle de Estoque "ver" e tag);
//                   05/12/2026: e/ou a aba Produtos só para consultar (erp_produtos: true, a permissão
//                   estoque_produtos), product-consulta.js.
// Atrás do portão (a página /erp com a marca data-erp-portao="1", que o servidor do ERP põe quando confia
// no Caddy, ERP_TRUST_PROXY=1), o GET /api/auth/me decide ANTES de desenhar: sem resposta, nada abre
// ("Tentar de novo", app.js erpAbrir). Fora dele (o ERP local, em localhost), é o completo de sempre.
//
// Este arquivo é o PRIMEIRO do index.html: antes de qualquer outro pedir algo ao servidor, o fetch da
// tela passa por aqui. Enquanto o nível não chega, todo pedido (menos o /me) espera; no completo, tudo
// segue; na Movimentação, só as rotas abaixo saem (nada de /api/erp-local/*, nem ao abrir nem ao reler).
// O servidor confere tudo de novo (o Caddy, o /api/estoque/*): isto só evita chamar o que não é da pessoa.
// 11/12/2026 (dono: "a aba Conferência é só do administrador"): a rota da Conferência (GET /api/estoque/conferencia)
// saiu daqui — quem entra por tag não vê a aba nem a chama (o servidor responde 403 admin_only a quem não é
// administrador). Entre 07/12 (M-634) e 11/12 ela esteve nesta lista.
const ERP_ROTAS_MOVIMENTACAO=['/api/auth/me','/api/estoque/consulta','/api/estoque/movimentacao','/api/estoque/movimentacao/entradas','/api/estoque/movimentacao/saidas','/api/estoque/check'];
// 11/12/2026 (dono, para o pessoal de vendas: "em estoque ... eles possam abrir"; "o pessoal de vendas podem alterar"):
// a página do produto da aba Produtos de consulta (product-consulta.js). Uma rota só, de caminho exato (o código vai
// na consulta e no corpo): GET abre a página (a caixinha Ver da tela "Estoque — aba Produtos" do grupo) e PUT grava os
// campos combinados (a caixinha Editar; o /me traz erp_produtos_editar). Só para quem tem a aba Produtos; quem tranca
// de verdade é o servidor (a caixinha, as tags de estoque da pessoa e a lista fechada de campos).
const ERP_ROTAS_PRODUTO=['/api/estoque/consulta/produto'];
// 09/12/2026 (Marco, os grupos de Cadastros › Usuários grupos: "pedidos também poderá ver"): o Pedidos só para
// consultar (o /me traz erp_pedidos: true; a permissão erp_pedidos de quem não é administrador, pedidos2.js:
// pvConsulta). A lista vem do DaVinci, já dentro da cerca da pessoa (POST /api/pedidos-consulta/lista), com a
// etiqueta, o corte e os vídeos dos pedidos da página (POST /api/pedidos-venda/expedicao) e o PDF das etiquetas
// marcadas (POST /api/estoque/pedidos/etiquetas, de quem tem o Controle de Estoque "ver"). Só para quem o tem.
// M-694 (10/12/2026): e a lista da subaba Manutenção (GET /api/pedidos-venda/manutencao, na cerca da pessoa). Gravar
// Técnico, Serviço ou Valor (/api/pedidos-venda/manutencao/<lançamento>) não sai daqui: a consulta é só leitura.
// M-1015 (17/12/2026): a lista da Manutenção saiu desta lista e vale pela linha Manutenção dos grupos
// (erpRotaDeManutencao, abaixo), com ou sem o Pedidos.
// 10/12/2026 (o pessoal do Controle de Estoque passa a trabalhar aqui): e as colunas Status na plataforma e Envio
// (POST /api/pedidos-venda/logistica) e Chamado (POST /api/pedidos-venda/chamados), as duas na cerca da pessoa.
// M-817 (12/12/2026): e o filtro Corte da barra (GET /api/pedidos-venda/cortes, só leitura, na cerca da pessoa;
// pedidos2-corte.js), no lugar da previsão de 11/12, que saiu.
// 16/12/2026 (Eduardo: Localização e Monitorar nos grupos): e a coluna Monitorar (GET /api/pedidos-venda/logistica/
// urgentes, só os grupos e só os pedidos da cerca da pessoa). A Nota (XML e DANFE) só com Notas fiscais "ver"
// (erpRotaDeNota, abaixo).
// 17/12/2026 (Eduardo: "se marcar que e para ver e para ver", "não pode ter uma trava"): e o catálogo do Filtrar da
// Descrição, do Código, da Categoria de venda, das Produtos condições e do Centro de custo (GET
// /api/pedidos-consulta/produtos, só os produtos dos pedidos da cerca da pessoa e só das colunas que o grupo abre).
const ERP_ROTAS_PEDIDOS=['/api/pedidos-consulta/lista','/api/pedidos-consulta/produtos','/api/pedidos-venda/expedicao','/api/estoque/pedidos/etiquetas','/api/pedidos-venda/logistica','/api/pedidos-venda/logistica/urgentes','/api/pedidos-venda/chamados','/api/pedidos-venda/cortes'];
const ERP_ROTA_NOTA_RE=/^\/api\/notas-fiscais\/pos-vendas\/nota\/[^/]{1,80}\/(?:xml|pdf)$/;
const erpRotaDeNota=(c,metodo)=>erpPessoa?.pedidos===true&&erpPessoa?.notas===true&&(c==='/api/notas-fiscais/pos-vendas/notas-produto'&&String(metodo||'GET').toUpperCase()==='POST'||String(metodo||'GET').toUpperCase()==='GET'&&ERP_ROTA_NOTA_RE.test(c));
// 11/12/2026 (Marco, depois da virada dos reembolsos: "ativa pedidos pra eles ver o reembolso", "quem usa hoje"): a
// subaba Reembolsos do Pedidos de consulta para as equipes de venda (o Pedidos dos grupos com a permissão `reembolso`,
// pedidos2-reembolsos.js): a lista, a janela do pedido, o Incluir e o Estornar do novo sem conta (DELETE …/<id>). A
// conta (…/<id>/conta), os fornecedores e a lixeira não saem daqui: são de quem abre o Pedidos inteiro.
// 14/12/2026 (Marco: "a parte de reembolso tem que ser incluída pra eles também"): e a soma da coluna Reembolso da
// lista de Pedidos (POST /api/pedidos-venda/reembolso, na cerca da pessoa), que abre a janela "Reembolsos do pedido".
const ERP_ROTAS_REEMBOLSOS=['/api/pedidos-venda/reembolsos','/api/pedidos-venda/reembolsos/pedido','/api/pedidos-venda/reembolso'];
const ERP_ROTAS_REEMBOLSOS_RE=/^\/api\/pedidos-venda\/reembolsos\/[0-9a-f-]{36}$/i;
const erpRotaDeReembolsos=c=>ERP_ROTAS_REEMBOLSOS.includes(c)||ERP_ROTAS_REEMBOLSOS_RE.test(c);
// M-794 (11/12/2026): a subaba Logística da tela Pedidos (pedidos2-logistica.js), só para quem abre a Pedidos: LER as
// regras e as situações do Bling (GET, Logística "ver"); GRAVAR (Logística "editar") só o que a subaba faz: incluir
// (POST …/status), remover várias (POST …/status/excluir-varios) e mudar uma (PATCH …/status/<id>). Aqui a cerca olha
// também o MÉTODO (revisão da M-794): quem só tem "ver" não manda o Incluir. E, para quem edita, a mesma leitura que a
// Logística do DaVinci faz para saber se a pessoa vê o Flex (GET /api/flex/acesso: o local de saída e se ela pode
// agir; nada do Flex em si). Nada mais da Logística.
const ERP_ROTAS_LOGISTICA=['/api/logistica/status','/api/logistica/opcoes'];
const ERP_ROTA_LOGISTICA_UMA_RE=/^\/api\/logistica\/status\/[0-9a-f-]{36}$/i;
const ERP_ROTA_SUSPENDER_RE=/^\/api\/pedidos-venda\/[0-9]{1,20}\/suspender-entrega$/;
const erpMarcaDe=(url,options,nome)=>{const h=options?.headers||url?.headers;if(!h)return '';return String((typeof h.get==='function'?h.get(nome):h[nome])??'');};
const erpRotaDeLogistica=(c,metodo,url,options)=>{
 if(erpPessoa?.pedidos!==true)return false;
 const m=String(metodo||'GET').toUpperCase();
 // O /api/flex/acesso só para a leitura da lista de Plataforma desta subaba (a marca do pedidos2-logistica.js): a
 // leitura geral do Flex (flex-tab.js) continua barrada na consulta (o painel Envio e a Situação da lista de Pedidos).
 if(c==='/api/flex/acesso')return m==='GET'&&erpPessoa?.logisticaEdita===true&&erpMarcaDe(url,options,'X-DaVinci-Logistica-Plataformas')==='1';
 if(m==='GET')return erpPessoa?.logistica===true&&ERP_ROTAS_LOGISTICA.includes(c);
 if(erpPessoa?.logisticaEdita!==true)return false;
 // M-1035 (17/12/2026): o "Suspender entrega" do painel "Envio do pedido", só com a Logística "editar".
 if(m==='POST'&&ERP_ROTA_SUSPENDER_RE.test(c))return true;
 if(m==='POST')return c==='/api/logistica/status'||c==='/api/logistica/status/excluir-varios';
 return m==='PATCH'&&ERP_ROTA_LOGISTICA_UMA_RE.test(c);
};
// 11/12/2026 (Marco, para tirar a tela antiga Operação › Produtos: "deixa eles de venda ali, as 3 equipes, ver essa
// parte de anúncio toda pra vincular"): as abas Anúncios e Produto x Anúncio (listings-tab.js, produto-anuncio.js)
// para quem tem a permissão `produtos` (o /me traz erp_anuncios: true). As leituras do ERP vêm pela API do DaVinci
// (GET /api/estoque-anuncios/*: a lista, os códigos do Filtrar, os produtos do menu Vincular, a Produto x Anúncio, a
// hora da cópia e o catálogo; POST …/releitura); vincular, desfazer, o estoque virtual e o Atualizar por conta são as
// rotas de sempre do DaVinci, com a permissão delas. Só para quem as tem.
const ERP_ROTAS_ANUNCIOS=['/api/vinculos/manual','/api/vinculos/manual/desfazer','/api/anuncios/atualizar-contas','/api/anuncios/atualizar-contas/contas','/api/anuncios/atualizar-um','/api/anuncios/vincular-ao-abrir','/api/produto-cadastros/listas'];
const ERP_ROTAS_ANUNCIOS_RE=/^\/api\/(estoque-anuncios\/[a-z-]+|jobs\/[0-9a-f-]{36}|product-links\/[0-9a-f-]{36}\/estoque-virtual)$/i;
const erpRotaDeAnuncios=c=>ERP_ROTAS_ANUNCIOS.includes(c)||ERP_ROTAS_ANUNCIOS_RE.test(c);
// M-1113 (18/12/2026): o botão "Flex" da aba Anúncios (listings-tab.js) aparece pela resposta de GET /api/flex/tags — a
// leitura das tags, de quem vê o Flex (o DaVinci responde 404 aos outros). Só a LEITURA sai daqui: ligar e desligar a
// tag (PUT /api/flex/tags/<tag>) é só do administrador, que abre o ERP inteiro. O /api/flex/acesso segue barrado.
const erpRotaDoBotaoFlex=(c,metodo)=>c==='/api/flex/tags'&&String(metodo||'GET').toUpperCase()==='GET';
// 11/12/2026 (Marco: "só admin e as equipes podem alterar ... as 3 de vendas"): o painel do pedido das três equipes de
// venda (erpPessoa.pedidoProdutos): o pedido lido do DaVinci na cerca dela e as rotas do Alterar, do Incluir e do
// Tirar produto (routers/pedido_alteracoes). Nada do ERP.
// 14/12/2026 (Marco: "tem que deixar as equipes mudar a situação"): e o painel "Situações do pedido" (o histórico e o
// Mudar situação: GET …/situacoes e POST …/situacao, routers/pedido_situacoes). A devolução por peça não vem junto.
const ERP_ROTAS_PEDIDO_PRODUTOS_RE=/^\/api\/pedidos-venda\/[0-9]{1,20}\/(?:alteracoes|produtos-com-estoque|trocar-produto|incluir-produto|tirar-produto|situacoes|situacao)$/;
const erpRotaDePedidoProdutos=c=>c==='/api/pedidos-consulta/resumo'||ERP_ROTAS_PEDIDO_PRODUTOS_RE.test(c);
// 13/12/2026 (dono: a etiqueta do envio próprio pelo Melhor Envio; desde 14/12/2026 no painel "Envio do pedido" da
// Pedidos, pedidos2-melhor-envio.js, sem a subaba): só para quem abre a Pedidos e tem a linha "Pedidos — Envios Melhor
// Envio" dos grupos. LER (GET) com "ver": a lista (a rota continua no DaVinci; a tela não a usa mais), o formulário de
// um pedido e o remetente padrão. GRAVAR com "editar": o formulário (PUT …/<pedido>), o remetente padrão (PUT …/remetente)
// e as etapas cotar, autorizar, carrinho, gerar, imprimir e rastreio; comprar, com a linha "comprar" (gasta o saldo);
// cancelar, com "excluir". 14/12/2026: a etiqueta guardada no DaVinci (GET …/<pedido>/etiqueta, com a DANFE) com
// "ver"; o aviso à Amazon de novo (POST …/<pedido>/avisar-amazon) com "editar"; o saldo da conta do Melhor Envio (GET …/saldo) com "comprar". O DaVinci confere tudo de novo
// (routers/melhor_envio_envios.py).
const ERP_ROTA_ME='/api/pedidos-venda/melhor-envio';
const ERP_ROTA_ME_RE=/^\/api\/pedidos-venda\/melhor-envio\/(?:remetente|[0-9]{1,20})(?:\/(cotar|autorizar|carrinho|comprar|gerar|imprimir|rastreio|cancelar|avisar-amazon|etiqueta))?$/;
const erpRotaDeMelhorEnvio=(c,metodo)=>{
 if(erpPessoa?.pedidos!==true||erpPessoa?.melhorEnvio!==true)return false;
 const m=String(metodo||'GET').toUpperCase();
 if(c===ERP_ROTA_ME)return m==='GET';
 if(c===`${ERP_ROTA_ME}/saldo`)return m==='GET'&&erpPessoa?.melhorEnvioCompra===true;
 const r=ERP_ROTA_ME_RE.exec(c);if(!r)return false;
 if(m==='GET')return !r[1]||(r[1]==='etiqueta'&&!c.includes('/remetente/'));
 if(m==='PUT')return !r[1]&&erpPessoa?.melhorEnvioEdita===true;
 if(m!=='POST'||!r[1]||r[1]==='etiqueta'||c.includes('/remetente/'))return false;
 if(r[1]==='comprar')return erpPessoa?.melhorEnvioCompra===true;
 if(r[1]==='cancelar')return erpPessoa?.melhorEnvioExclui===true;
 return erpPessoa?.melhorEnvioEdita===true;
};
// M-959 (16/12/2026, Prévia 167): a subaba Devolução da Pedidos para quem tem a linha Devoluções dos grupos (o /me traz
// erp_devolucao: true), com ou sem o Pedidos dos grupos. Só a LISTA (GET), na cerca da pessoa: o Financeiro
// (…/devolucoes/financeiro) é só do administrador e não sai daqui.
const ERP_ROTA_DEVOLUCAO='/api/pedidos-venda/devolucoes';
const erpRotaDeDevolucao=(c,metodo)=>erpPessoa?.devolucao===true&&c===ERP_ROTA_DEVOLUCAO&&String(metodo||'GET').toUpperCase()==='GET';
// 17/12/2026 (Eduardo: "a thatcher precisa ver o botão iniciar, ela que vai fazer a devolução", "o grupo dela no caso"):
// a janela "Devolução do pedido N" (ler e salvar) e as listas de Cadastros do produto que veio no Perdimento, para quem
// tem a linha Devoluções e o Pedidos dos grupos. Quem salva e de qual pedido o servidor decide (Devoluções "editar" e a
// equipe do pedido: routers/pedido_devolucao.py).
const ERP_ROTA_JANELA_DEVOLUCAO_RE=/^\/api\/pedidos-venda\/\d{1,20}\/devolucao$/;
const erpRotaDaJanelaDevolucao=(c,metodo)=>{
 if(erpPessoa?.devolucao!==true||erpPessoa?.pedidos!==true)return false;
 const m=String(metodo||'GET').toUpperCase();
 return ERP_ROTA_JANELA_DEVOLUCAO_RE.test(c)&&(m==='GET'||m==='POST')||c==='/api/produtos-incluir/opcoes'&&m==='GET';
};
// M-1015 (17/12/2026): a subaba Manutenção da Pedidos para quem tem a linha Manutenção dos grupos (o /me traz
// erp_manutencao: true), com ou sem o Pedidos. A LISTA (GET), na cerca da pessoa.
// 18/12/2026 (Eduardo: "O usuário thatcher não tem acesso para poder finalizar o produto"; "se marcar que é para ver é
// para ver"): com a caixinha Editar da mesma linha (o /me traz erp_manutencao_editar: true) saem também o PATCH de
// Técnico, Serviço e Valor (…/manutencao/<lançamento>) e a prévia e o POST do Finalizar (…/<lançamento>/finalizar). O
// servidor confere a caixinha e a cerca de novo (routers/pedido_manutencao.py); o Financeiro não sai daqui.
const ERP_ROTA_MANUTENCAO='/api/pedidos-venda/manutencao';
const ERP_ROTA_MANUTENCAO_UMA_RE=/^\/api\/pedidos-venda\/manutencao\/[0-9a-f-]{36}(\/finalizar)?$/i;
const erpRotaDeManutencao=(c,metodo)=>{
 if(erpPessoa?.manutencao!==true)return false;
 const m=String(metodo||'GET').toUpperCase();
 if(c===ERP_ROTA_MANUTENCAO)return m==='GET';
 if(erpPessoa?.manutencaoEdita!==true)return false;
 const r=ERP_ROTA_MANUTENCAO_UMA_RE.exec(c);if(!r)return false;
 return r[1]?m==='GET'||m==='POST':m==='PATCH';
};
// 17/12/2026: o envio do botão Manutenção da página do produto (só POST; o servidor confere a caixinha e a cerca).
const ERP_ROTA_MANUTENCAO_DO_ESTOQUE='/api/pedidos-venda/manutencao/do-estoque';
const erpRotaDaManutencaoDoEstoque=(c,metodo)=>erpPessoa?.manutencaoDoEstoque===true&&c===ERP_ROTA_MANUTENCAO_DO_ESTOQUE&&String(metodo||'GET').toUpperCase()==='POST';
const erpAtrasDoPortao=()=>document.body?.dataset?.erpPortao==='1';
// null = ainda lendo o /me; 'completo' | 'movimentacao' | 'nenhum'.
let erpNivel=erpAtrasDoPortao()?null:'completo';
// Na Movimentação: {editar: Controle de Estoque "editar", tags: as tags de estoque da pessoa, produtos e
// movimentacao: as abas que ela tem}.
let erpPessoa=null;
// 11/12/2026: os produtos que as abas Anúncios e Produto x Anúncio leem. No completo, os do state do ERP; no outro
// nível, o catálogo que a API do DaVinci entrega (GET /api/estoque-anuncios/catalogo: código, nome, tipo, categoria,
// situação e saldo; `lido` = quando chegou), lido por listings-tab.js (anuLeveLer).
let erpCatalogo=null;
const ERP_SEM_PRODUTOS=Object.freeze([]);
const erpProdutos=()=>erpNivel==='movimentacao'?erpCatalogo?.products||ERP_SEM_PRODUTOS:(typeof state!=='undefined'&&state?.products)||ERP_SEM_PRODUTOS;
let erpNivelAvisar=()=>{};
const erpNivelDecidido=new Promise(r=>{erpNivelAvisar=r;});
// O que a tela tentou pedir fora do nível (nunca saiu daqui).
const erpBarrados=[];
(function(){
 if(erpNivel){erpNivelAvisar(erpNivel);return;}
 document.body.classList.add('erp-nivel-lendo');
 const real=window.fetch.bind(window);
 const caminho=url=>{try{return new URL(String(url?.url??url),location.href).pathname;}catch(_){return '';}};
 const metodoDe=(url,options)=>options?.method||url?.method||'GET';
 const pode=(nivel,c,metodo,url,options)=>nivel==='completo'||nivel==='movimentacao'&&(ERP_ROTAS_MOVIMENTACAO.includes(c)||erpPessoa?.produtos===true&&ERP_ROTAS_PRODUTO.includes(c)||erpPessoa?.pedidos===true&&ERP_ROTAS_PEDIDOS.includes(c)||erpPessoa?.anuncios===true&&(erpRotaDeAnuncios(c)||erpRotaDoBotaoFlex(c,metodo))||erpPessoa?.pedidoProdutos===true&&erpRotaDePedidoProdutos(c)||erpPessoa?.reembolsos===true&&erpRotaDeReembolsos(c)||erpRotaDeLogistica(c,metodo,url,options)||erpRotaDeMelhorEnvio(c,metodo)||erpRotaDeDevolucao(c,metodo)||erpRotaDeManutencao(c,metodo)||erpRotaDaJanelaDevolucao(c,metodo)||erpRotaDaManutencaoDoEstoque(c,metodo)||erpRotaDeNota(c,metodo));
 const barrar=c=>{erpBarrados.push(c);return Promise.reject(new TypeError('Fora do acesso desta tela.'));};
 window.fetch=function(url,options){
  const c=caminho(url);
  if(c==='/api/auth/me')return real(url,options);
  const metodo=metodoDe(url,options);
  if(erpNivel===null)return erpNivelDecidido.then(n=>pode(n,c,metodo,url,options)?real(url,options):barrar(c));
  return pode(erpNivel,c,metodo,url,options)?real(url,options):barrar(c);
 };
 // Sem o nível, ou só com a Movimentação: menu, atalhos e cabeçalho do ERP não fazem nada.
 const MENUS='[data-page],[data-top-menu],[data-products-view],[data-open-order],[data-open-product],#back,#refresh,#quick-search button';
 document.addEventListener('click',e=>{
  if(erpNivel==='completo')return;
  const t=e.target?.closest?.(MENUS);
  if(t){e.preventDefault();e.stopImmediatePropagation();}
 },true);
 document.addEventListener('submit',e=>{
  if(erpNivel==='completo')return;
  if(e.target?.matches?.('#quick-search')){e.preventDefault();e.stopImmediatePropagation();}
 },true);
})();
// M-949 (15/12/2026): o /me manda as tags de ENVIO da pessoa, sem o ponto (cd, ci, dv, pi, ra, sp); a tela trabalha com
// as tags do código que elas abrem: o espelho de TAGS_DO_CODIGO (app/services/sku_tags.py). Quem cerca é o servidor.
const ERP_TAGS_DA_PESSOA={cd:['cd','mala','eletro'],dv:['dv','us']};
// A tag como a tela a mostra, com o ponto: ".pi".
const erpTagTexto=t=>`.${t}`;
function erpMelhorEnvioDe(me){
 const adm=me?.role==='admin',c=me?.permissions?.melhor_envio||{},k=me?.permissions?.melhor_envio_comprar||{};
 const ver=adm||c.view===true||c.edit===true||c.delete===true,exclui=adm||c.delete===true,edita=exclui||c.edit===true;
 return {melhorEnvio:ver,melhorEnvioEdita:ver&&edita,melhorEnvioExclui:ver&&exclui,melhorEnvioCompra:ver&&(adm||k.edit===true||k.delete===true)};
}
function erpPessoaDe(me){
 const tags=[...new Set((Array.isArray(me?.stock_tags)?me.stock_tags:[]).filter(t=>typeof t==='string').map(t=>t.trim().toLowerCase()).filter(Boolean).flatMap(t=>ERP_TAGS_DA_PESSOA[t]??[t]))];
 return {editar:me?.permissions?.controle_estoque?.edit===true,tags,produtos:me?.erp_produtos===true,movimentacao:me?.erp_movimentacao===true,
  // 11/12/2026: o Editar da tela "Estoque — aba Produtos" (a página do produto ganha o Salvar; o servidor diz, em cada
  // produto, quais campos a pessoa altera). Sem a aba Produtos não vale.
  produtosEditar:me?.erp_produtos===true&&me?.erp_produtos_editar===true,
  // 17/12/2026 (Eduardo: "nao fique so para admin"): o botão Manutenção da página do produto (a peça sai do Estoque e
  // entra em Pedidos › Manutenção): a linha Pedidos › Manutenção "editar" do grupo (erp_acesso.manda_do_estoque). Sem a
  // aba Produtos não vale.
  manutencaoDoEstoque:me?.erp_produtos===true&&me?.erp_manutencao_do_estoque===true,
  // 09/12/2026: o Pedidos de consulta; `imprime` = Controle de Estoque "ver" (as rotas da etiqueta são as de lá).
  // 11/12/2026: as abas Anúncios e Produto x Anúncio (a permissão `produtos`).
  anuncios:me?.erp_anuncios===true,
  // 11/12/2026 (Marco: "só admin e as equipes podem alterar ... as 3 de vendas"): as três equipes de venda abrem o
  // painel do pedido para o Alterar, o Incluir e o Tirar produto (erp_acesso.altera_produtos_do_pedido).
  pedidoProdutos:me?.erp_pedido_produtos===true,
  // M-959 (16/12/2026): a subaba Devolução da Pedidos (a linha Devoluções dos grupos, erp_acesso.ve_devolucao). Quem só
  // tem ela (sem `pedidos`) entra na tela Pedidos e vê só esta subaba (pedidos2.js, pvSemPedidos).
  devolucao:me?.erp_devolucao===true,
  pedidos:me?.erp_pedidos===true,imprime:me?.permissions?.controle_estoque?.view===true,
  // 10/12/2026: a subaba Manutenção (custo e valor) só para quem tem o Pedidos dos grupos (erp_pedidos "ver").
  // M-1015 (17/12/2026): pela linha Manutenção dos grupos (pedidos_manutencao "ver", com tag de estoque: o servidor manda
  // erp_manutencao, erp_acesso.ve_manutencao), com ou sem o Pedidos. Quem tem só ela entra na tela Pedidos e vê só esta
  // subaba (pedidos2.js, pvSemPedidos).
  manutencao:me?.erp_manutencao===true,
  // 18/12/2026: e grava nela (Técnico, Serviço, Valor e o Finalizar): a caixinha Editar da linha (erp_acesso.
  // edita_manutencao). Sem a Manutenção "ver" não vale.
  manutencaoEdita:me?.erp_manutencao===true&&me?.erp_manutencao_editar===true,
  // 11/12/2026: a subaba Reembolsos das equipes de venda (o Pedidos dos grupos + `reembolso` "ver"; "editar" inclui).
  // 16/12/2026: a coluna Nota da Pedidos de consulta (a rota das notas pede Notas fiscais "ver").
  notas:me?.role==='admin'||me?.permissions?.notas_fiscais?.view===true,
  reembolsos:me?.erp_pedidos===true&&me?.permissions?.erp_pedidos?.view===true&&me?.permissions?.reembolso?.view===true,
  reembolsosEdita:me?.erp_pedidos===true&&me?.permissions?.erp_pedidos?.view===true&&me?.permissions?.reembolso?.view===true&&me?.permissions?.reembolso?.edit===true,
  // M-794 (11/12/2026): a subaba Logística da Pedidos (as regras da Logística › Status): a linha Logística do cadastro
  // de grupos, "ver" para ler e "editar" para gravar (o administrador sempre, como no DaVinci). Na consulta, sem ela a
  // subaba não aparece; no Pedidos inteiro ela aparece sempre e, sem "editar", só lê.
  logistica:me?.role==='admin'||me?.permissions?.logistica?.view===true,
  logisticaEdita:me?.role==='admin'||me?.permissions?.logistica?.view===true&&me?.permissions?.logistica?.edit===true,
  // 13/12/2026: a etiqueta do Melhor Envio no painel do Envio da Pedidos (as linhas "Pedidos — Envios Melhor Envio" e
  // "… comprar a etiqueta" do cadastro de grupos; o administrador sempre). "editar" e "excluir" valem com qualquer caixinha da
  // linha marcada (como routers/melhor_envio_envios.pode); comprar precisa também da linha de cima.
  ...erpMelhorEnvioDe(me),
  // M-718 (10/12/2026): a aba Estoque › Gerente (a regra é a do gerente.js, gerentePodeDe). M-823 (Eduardo
  // 12/12/2026): o Gerente é só do administrador (o ERP inteiro); no nível restrito ele não abre (gerente.js,
  // gerenteVisivel). Estas duas ficam só como informação do /me.
  gerente:typeof gerentePodeDe==='function'&&gerentePodeDe(me),
  // M-724: o Gerente da Pedidos (gerente.js, gerentePedidosDe), separado de `pedidos` (quem abre a tela).
  gerentePedidos:typeof gerentePedidosDe==='function'&&gerentePedidosDe(me),
  colunas:me?.colunas&&typeof me.colunas==='object'?me.colunas:{}};
}
// 09/12/2026 (Marco: "ele não terá essa ideia de Layout: poderá ver o que for permitido para o grupo dele"): as
// colunas que os grupos da pessoa fecham numa tabela (Cadastros › Usuários grupos › Editar; as tabelas e as chaves
// são as de apps/api/app/services/acesso_colunas.py; o /me traz o resultado em `colunas`). Só para quem não é
// administrador (o completo vê tudo, sempre com Layout). {ocultas: Set das chaves fechadas, semLayout: sem o botão
// Layout nesta tabela — valem as liberadas, na ordem de fábrica}.
const ERP_SEM_COLUNAS_FECHADAS={ocultas:new Set(),semLayout:false,padrao:null,situacoes:null};
let erpColunasLidas=null,erpColunasDe=null;
function erpColunasDoGrupo(tabela){
 if(erpNivel!=='movimentacao'||!erpPessoa)return ERP_SEM_COLUNAS_FECHADAS;
 if(erpColunasDe!==erpPessoa){erpColunasDe=erpPessoa;erpColunasLidas=new Map();}
 if(!erpColunasLidas.has(tabela)){
  const r=erpPessoa.colunas?.[tabela];
  // 11/12/2026: `padrao` (o Layout liberado do operador de estoque, acesso_colunas.da_pessoa) = as colunas que a tela
  // marca enquanto a pessoa não escolhe as dela; null = as de fábrica da tela.
  // 11/12/2026: `situacoes` (o pessoal de armazém, erp_acesso.SITUACOES_DO_ARMAZEM) = as situações do pedido que a
  // pessoa lê na tela Pedidos (o servidor já cerca a lista nelas); null = todas.
  erpColunasLidas.set(tabela,{ocultas:new Set(Array.isArray(r?.ocultas)?r.ocultas.map(String):[]),semLayout:r?.sem_layout===true,
   padrao:Array.isArray(r?.padrao)?new Set(r.padrao.map(String)):null,
   situacoes:Array.isArray(r?.situacoes)&&r.situacoes.length?r.situacoes.map(Number):null});
 }
 return erpColunasLidas.get(tabela);
}
