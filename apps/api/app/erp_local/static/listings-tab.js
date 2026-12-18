'use strict';
// M-162/M-163 (Produtos 2, 29/11/2026): a aba Anúncios refeita e, na própria linha, o vínculo manual
// e o estoque virtual. As linhas vêm prontas do ERP (GET /api/erp-local/anuncios: a cópia do DaVinci
// com o catálogo do ERP, já filtradas, em ordem e por página no servidor). A aba não grava nada no
// ERP: só chama as rotas do DaVinci (vincular, desfazer, estoque virtual, Atualizar por conta) e pede
// ao ERP a releitura da cópia. Barra, Layout e Excel no padrão da lista de Produtos (product-list.js):
// as mesmas classes (catalog-bar…, p2-grid, p2-layout…), com atributos próprios (data-lst-…,
// data-atualizar-…) para os cliques de lá não agirem aqui nem os daqui lá.

// Abas em A–Z (M-162 item 1). M-795 (11/12/2026, regra do dono para toda tela com Gerente): o Gerente é a 1ª aba e é
// nela que o Estoque abre (productsEntrar, chamado pelo app.js); as demais seguem em A–Z. Até 11/12 a lista abria em
// Produtos, e continua abrindo nela no ERP aberto sozinho (fora do DaVinci, sem o Gerente). A aba "Produto x Anúncio" (M-164) mora em
// produto-anuncio.js (productAdsPage) e usa a mesma barra, o mesmo Layout, o mesmo Excel e o mesmo
// Atualizar daqui (lstBar, lstLayoutMenu, os cliques data-lst-… e atualizarBotao/atualizarFaixa).
let productsView='products';
// M-710 (10/12/2026): a linha de vistas "Todos os anúncios | Anúncios Flex" e a vista Anúncios Flex saíram (pedido
// do dono: "Exclua a subaba Anúncios Flex, pois todas as informações ficarão em Anúncios"): a tabela abre direto.
// O Flex de cada anúncio está nas colunas Estoque Flex e Flex daqui, só para quem vê o Flex (GET /api/flex/acesso,
// flex-tab.js). O acesso continua sendo lido aqui (productViewTabs), como antes.
// M-256 (02/12/2026): a aba "Movimentação" (product-movement.js, com estado e cliques próprios). 07/12/2026 (M-634): e a
// "Conferência" (product-conferencia.js). M-795: todas em A–Z pelo nome (até 11/12, Movimentação e Conferência vinham
// depois de Produtos).
const productViews=[['listings','Anúncios'],['product_ads','Produto x Anúncio'],['products','Produtos'],['movimentacao','Movimentação'],['conferencia','Conferência']].sort((a,b)=>a[1].localeCompare(b[1],'pt-BR'));
const productViewOn=id=>productsView===id;
// M-718 (10/12/2026): e "Gerente", para quem o vê (gerente.js: gerenteAbaVisivel; no completo, o administrador liberado).
// M-795: o Gerente na frente (até 11/12, por último).
const productViewsDaPessoa=()=>typeof gerenteAbaVisivel==='function'&&gerenteAbaVisivel()?[[GERENTE_VIEW,'Gerente'],...productViews]:productViews;
// M-795: a aba de entrada, uma vez por carga (1ª carga e F5), na 1ª vez que a pessoa entra no Estoque — abrindo nele
// (#products) ou pelo menu depois (products() do app.js chama; o nível da pessoa já é conhecido, porque o completo só
// desenha o Estoque com o state). Quem vê o Gerente entra nele. Sem o Gerente na tela (o ERP local aberto sozinho,
// fora do DaVinci), a regra não vale e fica como era (Produtos). Não mexe quando um produto foi pedido (o endereço
// #products/CÓDIGO ou a mensagem erp-abrir-produto: openProductBySku chama productsEntradaFeita) nem com um produto
// aberto. Depois da 1ª entrada, a aba em que a pessoa estava continua quando ela volta ao Estoque.
let productsEntrou=false;
function productsEntradaFeita(){productsEntrou=true;}
function productsEntrar(){
 if(productsEntrou||page!=='products')return;
 productsEntrou=true;
 if(editingProduct||location.hash.slice(1).split('/')[1])return;
 if(anuAbaPedida()&&anuAbrirAba())return;
 if(typeof gerenteAbaVisivel==='function'&&gerenteAbaVisivel())productsView=GERENTE_VIEW;
}
// M-1114 (18/12/2026): o Estoque aberto já na aba Anúncios — /erp?embed=1&aba=anuncios#products (o quadro que nasce
// pelo link) ou a mensagem erp-abrir-anuncios da moldura (components/ErpTelas.vue, o quadro já carregado). O link
// antigo da sub-aba Logística › Flex › Anúncios Flex (que saiu) leva para cá, onde mora o botão Flex. Só para quem vê
// a aba (o completo, ou a consulta com as abas de anúncios); o ?aba= sai do endereço (um F5 não abre de novo).
const anuAbaPedida=()=>{try{return new URLSearchParams(location.search).get('aba')==='anuncios';}catch(_){return false;}};
function anuAbrirAba(){
 if(!(erpNivel==='completo'||erpPessoa?.anuncios===true))return false;
 page='products';productsView='listings';editingProduct=null;
 try{
  const q=new URLSearchParams(location.search);
  if(q.has('aba')){q.delete('aba');const qs=q.toString();history.replaceState(history.state,'',`${location.pathname}${qs?'?'+qs:''}#products`);}
 }catch(_){}
 return true;
}
window.addEventListener('message',e=>{
 if(e.origin!==location.origin||e.source!==window.parent||e.data?.tipo!=='erp-abrir-anuncios')return;
 // Um cadastro de produto aberto fica como está (a pessoa está nele).
 if(editingProduct)return;
 if(!anuAbrirAba())return;
 productsEntrou=true;
 if(erpNivel==='movimentacao'||typeof state!=='undefined'&&state)render();
});
function productViewTabs(){if(typeof flexAcessoEnsure==='function')flexAcessoEnsure();return `<div id="products-view-tabs" class="reference-tabs products-view-tabs" role="tablist" aria-label="Produtos e anúncios">${productViewsDaPessoa().map(([id,label])=>`<button type="button" role="tab" data-products-view="${id}" aria-selected="${productViewOn(id)}" class="${productViewOn(id)?'active':''}">${label}</button>`).join('')}</div>`;}

// Colunas na ordem de fábrica (M-162 item 5): chave, nome (no Layout e no cabeçalho) e largura em px
// (a mesma do .lst-col-<chave> do bling-layout.css). Abre com 9: sem Equipe e sem os dois nomes. A
// Situação tem 120 (eram 100) desde 30/11: "Nada a vincular" não cabia inteiro. M-274 (03/12/2026): "Código do
// anúncio" e "Código do produto" no lugar de "SKU do…" (cabeçalho, Layout e Excel); as chaves não mudam.
// M-710 (10/12/2026): Estoque Flex e Flex entre Estoque produto e Situação (14 colunas), 110px, marcadas de
// fábrica, só para quem vê o Flex (anuFlexVe): para os outros a tabela, o Layout e o Excel seguem com as 12.
const anuColumns=[
 ['plataforma','Plataforma',110],['conta','Conta',110],['equipe','Equipe',72],['anuncio','Anúncio',140],['variacao','Anúncio variação',140],
 ['nome_anuncio','Nome do anúncio',240],['nome_produto','Descrição do produto',240],['sku_anuncio','Código do anúncio',200],['sku_produto','Código do produto',200],
 ['estoque_anuncio','Estoque anúncio',110],['estoque_produto','Estoque produto',110],['estoque_flex','Estoque Flex',110],['flex','Flex',110],['situacao','Situação',160],
].map(([key,label,width])=>({key,label,width}));
const ANU_FLEX_COLUNAS=new Set(['estoque_flex','flex']);
const anuFlexVe=()=>typeof flexAcesso!=='undefined'&&flexAcesso.ok===true;
const anuColunasDeFabrica=()=>anuFlexVe()?anuColumns:anuColumns.filter(c=>!ANU_FLEX_COLUNAS.has(c.key));
const ANU_COLUMNS_KEY='erp.produtos2.anuncios.colunas',anuHiddenByDefault=new Set(['equipe','nome_anuncio','nome_produto']);
// A escolha de colunas fica neste navegador ({chave: true/false}); sem navegador que guarde, o padrão.
let anuColumnChoice=null;
function anuColumnShown(key){
 if(!anuColumnChoice){anuColumnChoice={};try{const saved=JSON.parse(localStorage.getItem(ANU_COLUMNS_KEY)||'{}');if(saved&&typeof saved==='object')for(const c of anuColumns)if(typeof saved[c.key]==='boolean')anuColumnChoice[c.key]=saved[c.key];}catch(_){}}
 return anuColumnChoice[key]??!anuHiddenByDefault.has(key);
}
function anuColumnSet(keys,shown){
 anuColumnShown('');for(const key of keys)anuColumnChoice[key]=shown;
 try{localStorage.setItem(ANU_COLUMNS_KEY,JSON.stringify(Object.fromEntries(anuColumns.map(c=>[c.key,anuColumnShown(c.key)]))));}catch(_){}
}
// M-467 (04/12/2026): a ordem das colunas é a da pessoa, pelo menu Layout (app.js, ordemLista): tabela, Layout e Excel.
const ANU_ORDEM={attr:'data-lst-ordem',colunas:['erp.produtos2.anuncios.colunas_ordem',anuColunasDeFabrica],desenhar:foco=>{anuRender();anuRefocus(foco);}};
const anuVisibleColumns=()=>ordemLista(ANU_ORDEM).filter(c=>anuColumnShown(c.key));

// Filtros: cada um guarda o que foi DESMARCADO (tudo marcado = sem filtro; nada marcado = nenhuma
// linha, sem perguntar ao ERP). Plataforma, Contas e Equipes são os botões da barra e também o
// "Filtrar" dessas colunas no Layout (o mesmo estado). Não ficam guardados: zeram ao recarregar.
// Só a Situação tem outro "sem filtro" (ANU_NEUTRO): "Produto não encontrado" e "Nada a vincular" desmarcados, como a
// lista abre (M-812; até 12/12, só o "Nada a vincular").
const anuFilterNames={plataforma:'Plataforma',conta:'Contas',equipe:'Equipes',situacao:'Situação',estoque_anuncio:'Estoque anúncio',virtual:'Estoque virtual',estoque_produto:'Estoque produto',estoque_flex:'Estoque Flex',flex:'Flex'};
const ANU_STOCK=[['negativo','Negativo'],['positivo','Positivo'],['zerado','Zerado']];
// M-710: as opções do Estoque Flex e do Flex (as chaves do ERP, M-709), em A–Z. São o botão "Filtrar" da barra
// e também o "Filtrar" dessas duas colunas no Layout (o mesmo estado).
const ANU_FLEX_ESTOQUE=[['com_estoque','Com estoque'],['sem_flex','Sem Flex'],['zerado','Zerado']];
const ANU_FLEX=[['ativado','Ativado'],['desativado','Desativado'],['sem_flex','Sem Flex']];
const ANU_FLEX_FILTROS=['estoque_flex','flex'];
// O "Filtrar" de cada coluna no Layout; no Estoque anúncio, à parte, Com/Sem virtual (item 8).
const anuLayoutFilters={plataforma:['plataforma'],conta:['conta'],equipe:['equipe'],sku_anuncio:['codigo_anuncio'],sku_produto:['codigo_produto'],estoque_anuncio:['estoque_anuncio','virtual'],estoque_produto:['estoque_produto'],estoque_flex:['estoque_flex'],flex:['flex'],situacao:['situacao']};
// M-774 (Prévia 144, 11/12/2026): o nome de cada plataforma é o do cadastro Plataforma (M-756), o mapa código → nome
// da função única do chrome.js (o state do ERP ou, para quem abre pela API do DaVinci, o plataformas_cadastro da lista
// e da Produto x Anúncio: uma leitura só, que vale para Anúncios, Produto x Anúncio e lixeira, abra a aba que abrir).
// Enquanto o mapa não chega, ou com código fora dele: o plataforma_nome do ERP e, sem ele, o código. Até 11/12 era a
// cópia fixa ANU_PLATFORMS (10 nomes, sem Site; ML "Mercado Livre").
const anuPlataformaNome=(codigo,...doErp)=>plataformaDoCadastro(codigo)||doErp.find(n=>String(n??'').trim())||String(codigo??'');
// Situação (30/11): quem decide é o ERP. "Nada a vincular" = nada a fazer agora (encerrado na loja, não publicado
// na Magalu, sem código na loja; o ERP diz qual no motivo) e, sem o filtro de Situação, fica fora da lista: o ERP
// só diz quantos (fora_da_lista). Por isso a caixa "Nada a vincular" abre desmarcada: é esse o "sem filtro" da
// Situação (nada vai ao ERP e o Layout não acende); com todas marcadas, todas vão ao ERP e a lista (e o Excel)
// traz tudo.
// M-812 (12/12/2026): o "Avulso" (xx1, xx2…) saiu — esses anúncios são "Sem vínculo" (ou "Anúncio desativado"). O
// "Produto excluído no Bling" e o "Nenhum produto ativo com esse código" viraram um texto só, "Produto não
// encontrado" (a tela não cita o Bling), com opção própria no filtro, que também abre desmarcada e fica fora da
// lista como o "Nada a vincular". "Anúncio desativado" = sem vínculo e desativado na loja (o ERP decide pelo
// status da loja), marcado de fábrica.
const ANU_NADA='Nada a vincular',ANU_NADA_CHAVE='nada_a_vincular',ANU_NAO_ENCONTRADO_CHAVE='produto_nao_encontrado';
const ANU_SITUACOES=[['sem_vinculo','Sem vínculo'],['vinculado','Vinculado'],['anuncio_desativado','Anúncio desativado'],[ANU_NAO_ENCONTRADO_CHAVE,'Produto não encontrado'],[ANU_NADA_CHAVE,ANU_NADA]];
const ANU_NEUTRO={situacao:[ANU_NAO_ENCONTRADO_CHAVE,ANU_NADA_CHAVE]};
// As Situações que ficam fora da lista sem o filtro (os textos que o ERP manda).
const ANU_FORA_SITUACOES=new Set(['Produto não encontrado',ANU_NADA]);
let anuOff=Object.fromEntries(Object.keys(anuFilterNames).map(k=>[k,new Set(ANU_NEUTRO[k]||[])]));
// M-274 (03/12/2026): o "Filtrar" do Código do anúncio e do Código do produto (só no Layout desta aba). A
// lista de códigos vem do ERP (GET /api/erp-local/anuncios/codigos, até 50 por vez, com a busca da caixa) e o
// filtro vai ao ERP como modo + códigos (M-269): "menos" = todos menos os desmarcados (o começo, sem filtro
// enquanto a lista está vazia) e "so" = só os marcados (vazio: nenhuma linha). Os códigos ficam sem maiúscula
// nem espaço nas pontas, um por linha; "(em branco)" vai como __branco__. Não ficam guardados.
const ANU_BRANCO='__branco__',ANU_COD_MAX=4000,ANU_COD_TETO='Códigos demais neste filtro. Nada mudou.';
const ANU_COD_COLUNA={codigo_anuncio:'anuncio',codigo_produto:'produto'};
const anuNorm=v=>String(v??'').trim().toLowerCase();
const anuCodNovo=()=>({modo:'menos',lista:new Set(),busca:'',buscou:'',itens:null,total:0,em_branco:0,erro:'',teto:false,seq:0,timer:0});
const anuCodigos={codigo_anuncio:anuCodNovo(),codigo_produto:anuCodNovo()};
const anuCodOn=c=>c.modo==='so'||c.lista.size>0;
const anuCodMarcado=(c,v)=>c.lista.has(anuNorm(v))===(c.modo==='so');
const anuCodTexto=lista=>[...lista].join('\n');
// As opções de Plataforma/Contas/Equipes vêm da resposta do ERP e ficam até a próxima resposta boa.
let anuLists={plataformas:[],contas:[],equipes:[]};
const anuAZ=(a,b)=>a[1].localeCompare(b[1],'pt-BR');
function anuOptions(key){
 if(key==='plataforma')return anuLists.plataformas.filter(p=>Number(p.contas)>0).map(p=>[String(p.id),anuPlataformaNome(p.id,p.nome)]).sort(anuAZ);
 if(key==='conta')return anuLists.contas.map(c=>[String(c.nome),String(c.nome)]).sort(anuAZ);
 // M-941: o Nome do cadastro Equipe em A–Z (chrome.js); o valor continua o número (é ele que vai no endereço).
 if(key==='equipe')return anuLists.equipes.map(e=>[String(e),equipeDoCadastro(e)||ANU_DASH]).sort((a,b)=>erpEquipeAZ(a[1],b[1]));
 if(key==='situacao')return ANU_SITUACOES;
 if(key==='virtual')return [['com','Com virtual'],['sem','Sem virtual']];
 if(key==='estoque_flex')return ANU_FLEX_ESTOQUE;
 if(key==='flex')return ANU_FLEX;
 return ANU_STOCK;
}
// As contas das duas abas: lstChecked/lstFilterOn/lstNothing valem para qualquer aba (t = o objeto
// dela, ver lstT mais abaixo); estas três são as da aba Anúncios. Filtro ligado = o desmarcado não é o
// "sem filtro" da chave: nada desmarcado, ou o t.neutral dela (só a Situação da aba Anúncios tem).
const lstChecked=(t,key)=>t.options(key).map(([v])=>v).filter(v=>!t.off[key].has(v));
const lstFilterOn=(t,key)=>{if(t.codes?.[key])return anuCodOn(t.codes[key]);const off=t.options(key).map(([v])=>v).filter(v=>t.off[key].has(v)),base=t.neutral?.[key]||[];return off.length!==base.length||off.some(v=>!base.includes(v));};
const lstNothing=t=>Object.keys(t.off).some(k=>t.options(k).length>0&&!lstChecked(t,k).length)||Object.values(t.codes||{}).some(c=>c.modo==='so'&&!c.lista.size);
const anuChecked=key=>lstChecked(anuTab,key);
const anuFilterOn=key=>lstFilterOn(anuTab,key);
const anuNothing=()=>lstNothing(anuTab);
// M-359 (03/12/2026): Código do produto e Estoque produto pelo NÚMERO (o código sem a tag de envio de cada peça).
// O ERP não tem a lista Tag de envio: a tela manda as tags que Cadastros respondeu (numeroTags, product-number.js)
// nos pedidos da lista, do Excel e do Filtrar, e cada linha volta com produto_numero e o "SKU diferente" já pelo
// número. Sem as tags, ou sem produto_numero na resposta, o Código do produto como antes (pelo código).
// M-710 (10/12/2026): o Estoque produto não é mais somado aqui: é o número do servidor (M-709, a soma do Estoque de
// venda de todos os armazéns, com ou sem as tags), como veio na linha.
// 11/12/2026 (Marco: as 3 equipes de venda veem os anúncios aqui para vincular): fora do nível completo (nivel.js),
// as duas abas são as mesmas e só muda de onde vem a leitura: o navegador não fala com o ERP, quem lê é a API do
// DaVinci (/api/estoque-anuncios/*, a permissão `produtos`). Os produtos (nome, situação e saldo: o que as abas
// usavam do state) vêm do catálogo de lá, relido a cada minuto com a aba na tela, como o state do completo.
const anuLeve=()=>erpNivel==='movimentacao';
const ANU_ROTAS_ERP={lista:'/api/erp-local/anuncios',codigos:'/api/erp-local/anuncios/codigos',produtos:'/api/erp-local/anuncios/produtos','produto-anuncio':'/api/erp-local/produto-anuncio',releitura:'/api/erp-local/anuncios/releitura',copia:'/api/erp-local/reference',venda:'/api/erp-local/anuncios/venda'};
const anuRota=nome=>anuLeve()?`/api/estoque-anuncios/${nome}`:ANU_ROTAS_ERP[nome];
// A marca de "os produtos mudaram": o state do ERP no completo, o catálogo no outro nível.
const anuEpoca=()=>anuLeve()?erpCatalogo?.lido||null:stateAt;
const ANU_LEVE_MS=60000,ANU_LEVE_FORA='O Estoque não respondeu: o nome e o estoque dos produtos podem faltar. A tela tenta de novo sozinha.';
let anuLeveLendo=false,anuLeveEm=-Infinity,anuLeveTentou=false;
function anuLeveGarantir(){if(anuLeve()&&!anuLeveLendo&&Date.now()-anuLeveEm>=ANU_LEVE_MS)anuLeveLer();}
// Antes da 1ª resposta do catálogo a lista espera (senão leria duas vezes ao abrir).
const anuLeveEsperando=()=>anuLeve()&&!anuLeveTentou;
async function anuLeveLer(){
 anuLeveLendo=true;let d=null;
 try{const r=await fetch('/api/estoque-anuncios/catalogo',{credentials:'same-origin',headers:{Accept:'application/json'}});d=r.ok?await r.json().catch(()=>null):null;}catch(_){}
 anuLeveLendo=false;anuLeveEm=Date.now();
 const veio=!!d&&Array.isArray(d.products),primeira=!anuLeveTentou;anuLeveTentou=true;
 if(veio)erpCatalogo={products:d.products,lido:new Date()};
 else if(primeira&&typeof message==='function')message(ANU_LEVE_FORA,true);
 if((veio||primeira)&&page==='products'&&!editingProduct&&lstNaAba())anuRender();
}
setInterval(()=>{if(anuLeve()&&erpPessoa?.anuncios&&page==='products'&&lstNaAba()&&!document.hidden)anuLeveGarantir();},15000);
const ANU_TAGS_MAX=2000,ANU_TAGS_ESPERA=3000; // letras que o ERP aceita; ms que a lista espera pelas tags
function anuPorNumero(p){
 const tags=numeroTags().join(',');
 if(tags&&tags.length<=ANU_TAGS_MAX){p.set('por_numero','1');p.set('tags_envio',tags);}
 return p;
}
// Ainda sem as tags, quem pede as linhas as lê e espera: um pedido por state; sem resposta no prazo, segue sem elas.
let anuTagsDe,anuTagsVindo;
function anuTagsEsperar(){
 if(anuTagsDe!==anuEpoca()){
  let t;anuTagsDe=anuEpoca();
  anuTagsVindo=Promise.race([loadCatalogLists(),new Promise(r=>{t=setTimeout(r,ANU_TAGS_ESPERA);})]).catch(()=>{}).finally(()=>clearTimeout(t));
 }
 return anuTagsVindo;
}
// O que já estava marcado no Filtrar do Código do produto quando as tags chegaram (ou mudaram) passa para o número.
let anuCodTags='';
function anuCodTagsSync(){
 const tags=numeroTags().join(',');if(tags===anuCodTags)return;
 anuCodTags=tags;
 const c=anuCodigos.codigo_produto;c.lista=new Set([...c.lista].map(v=>v===ANU_BRANCO?v:numeroDoCodigo(v)));
 if(anuMenu==='layout'&&anuLayoutOpen.has('sku_produto'))anuCodLer('codigo_produto');
}
// Os parâmetros do contrato (§3): listas separadas por vírgula, só dos filtros ligados.
function anuParams(){
 anuCodTagsSync();
 const p=anuPorNumero(new URLSearchParams()),q=anuQuery.trim().slice(0,LST_QUERY_MAX);if(q)p.set('q',q);
 // M-710: o Estoque produto da coluna, do Filtrar e do Excel é o Estoque de venda do servidor (M-709, a soma de
 // todos os armazéns): sem este parâmetro o servidor dá a conta de antes (M-359), para a tela antiga.
 p.set('estoque_de_venda','1');
 // M-710: os filtros do Flex só valem para quem vê o Flex.
 for(const key of Object.keys(anuOff))if(anuFilterOn(key)&&(anuFlexVe()||!ANU_FLEX_FILTROS.includes(key)))p.set(key,anuChecked(key).join(','));
 // M-274: o modo e os códigos (um por linha), só com o filtro ligado.
 for(const [key,c] of Object.entries(anuCodigos))if(anuCodOn(c)){p.set(`${key}_modo`,c.modo);p.set(key,anuCodTexto(c.lista));}
 return p;
}

// A página: lida de novo quando muda o pedido (busca, filtros, página) ou o state do ERP (o de cada
// minuto no modo consulta, o Atualizar do alto): o Estoque produto acompanha a lista de Produtos.
const ANU_PAGE=100;
let anuQuery='',anuOffset=0,anuData=null,anuError='',anuKey=null,anuFrom=null,anuSeq=0,anuLoading=false;
const anuOnTab=()=>page==='products'&&!editingProduct&&productsView==='listings';
function anuAsk(){const p=anuParams();p.set('offset',String(anuOffset));p.set('limit',String(ANU_PAGE));return p.toString();}
function anuEnsure(){
 if(anuLeveEsperando())return;
 const key=anuAsk();
 if(key===anuKey&&anuFrom===anuEpoca())return;
 if(anuNothing()){anuKey=key;anuFrom=anuEpoca();anuSeq++;anuLoading=false;anuError='';anuData={...(anuData||{}),rows:[],total:0,fora_da_lista:0,fora_por_situacao:null,offset:0,contas_visiveis:[]};return;}
 anuLoad(key);
}
async function anuLoad(key){
 anuKey=key;anuFrom=anuEpoca();const seq=++anuSeq;anuLoading=true;
 // M-359: as tags chegando, a tela redesenha e pede de novo (outro seq); senão, segue daqui.
 if(!catalogLists){await anuTagsEsperar();if(seq!==anuSeq)return;key=anuKey=anuAsk();}
 let d=null,error='';
 try{
  const r=await fetch(anuRota('lista')+'?'+key,{headers:{Accept:'application/json'}});d=await r.json().catch(()=>null);
  if(!r.ok||!d||!Array.isArray(d.rows))throw new Error(d?.message||d?.detail?.message||(typeof d?.detail==='string'?d.detail:'')||'Não foi possível ler os anúncios.');
 }catch(e){error=e?.message||'Não foi possível ler os anúncios.';d=null;}
 if(seq!==anuSeq)return;
 anuLoading=false;anuError=error;
 if(d){
  anuData=d;erpPlataformasGuardar(d.plataformas_cadastro);erpEquipesGuardar(d.equipes_cadastro);
  for(const r of d.rows)if(r&&typeof r==='object')anuDoServidor.set(r,anuVendaDe(r));
  anuLists={plataformas:Array.isArray(d.plataformas)?d.plataformas:anuLists.plataformas,contas:Array.isArray(d.contas)?d.contas:anuLists.contas,equipes:Array.isArray(d.equipes)?d.equipes.map(String):anuLists.equipes};
  anuOverlayPrune(d.copia?.captured_at);anuSairamPrune(d.copia?.captured_at);
  anuVendaReler();
  // A lista encolheu (outra cópia) e a página passou do fim: a última que existe.
  const total=Number(d.total||0);if(total>0&&anuOffset>=total){anuOffset=Math.floor((total-1)/ANU_PAGE)*ANU_PAGE;anuKey=null;}
 }
 if(anuOnTab())anuRender();
}

// M-163 item 7: a linha muda na hora com a resposta da rota e fica assim (por chave_id) até chegar
// cópia com captured_at mais novo que a gravação. A cópia que estava na tela na hora da gravação
// nunca vale, nem com o relógio do navegador atrasado (a hora é a maior entre a do servidor e a daqui).
const anuOverlay=new Map(),anuBusy=new Map();
function anuOverlaySet(row,campos,serverAt){
 const old=anuOverlay.get(row.chave_id),at=Math.max(Date.parse(serverAt||'')||0,Date.now());
 anuOverlay.set(row.chave_id,{campos:{...(old?.campos||{}),...campos},at,copia:anuData?.copia?.captured_at||null});
}
function anuOverlayPrune(captured){
 const t=Date.parse(captured||'');if(!t)return;
 for(const [key,o] of anuOverlay)if(captured!==o.copia&&t>o.at)anuOverlay.delete(key);
}
// M-710 (10/12/2026): os números do servidor de cada linha (M-709): Estoque produto (a soma do Estoque de venda de
// todos os armazéns), sem registro no Estoque, o armazém e o Estoque Flex da conta, o Flex e o Flex lido na loja.
// Valem como vieram na leitura da lista: o que a aba Produtos troca ao vivo na linha (anuStockPaint, product-stock.js,
// que põe o Disponível do código) não vale aqui. Mudam com a próxima leitura da lista (o state novo, o Atualizar, outra
// página ou filtro) e, na linha vinculada ou desfeita agora, com a resposta de GET /api/erp-local/anuncios/venda,
// guardada na sobreposição (campos.venda).
const ANU_VENDA=['estoque_produto','sem_registro_estoque','armazem_flex','estoque_flex','flex','flex_loja'];
const anuVendaDe=r=>Object.fromEntries(ANU_VENDA.map(k=>[k,k==='sem_registro_estoque'?r[k]===true:r[k]??null]));
const anuDoServidor=new WeakMap();
function anuWithOverlay(r){
 const o=anuOverlay.get(r.chave_id),l={...r,...anuDoServidor.get(r),...(o?{...o.campos,...o.campos.venda}:{})};
 // M-359: na lista por número, toda linha (a lida e a do vínculo feito ou desfeito agora) tem o número e a marca da
 // função única. Fora do "Vinculado" (sem vínculo, ou ainda preso a um produto excluído), sem número.
 if(r.produto_numero===undefined)return l;
 const sku=l.situacao==='Vinculado'&&l.produto_sku||'',numero=numeroDoCodigo(sku);
 return {...l,produto_numero:numero,sku_diferente:l.sku_diferente&&numeroDoCodigo(l.sku_anuncio)!==numero};
}
const anuRows=()=>(anuData?.rows||[]).filter(r=>!anuSairam.has(r.chave_id)).map(anuWithOverlay);
// A linha como o ERP deu (a cópia), sem o que mudou agora na tela.
const anuCopyRow=chave=>(anuData?.rows||[]).find(r=>r.chave_id===chave)||null;
const anuRowOf=chave=>{const r=anuCopyRow(chave);return r&&anuWithOverlay(r);};
const anuNum=v=>v===null||v===undefined||v===''||!Number.isFinite(Number(v))?null:Number(v);
const anuSel=v=>String(v).replace(/["\\]/g,'\\$&');
const anuAnchor=(chave,tipo)=>`[data-lst-anchor="${anuSel(`${chave}|${tipo}`)}"]`;

// Células: centradas com a linha à esquerda (os nomes à esquerda), códigos e SKUs em letra de máquina,
// texto longo com "…" e a dica, vazio "—".
const ANU_DASH='—';
const anuTip=t=>t?` title="${esc(t)}"`:'';
// M-658 (08/12/2026): o "Nome do produto" é o nome de agora do cadastro do ERP (products.name, como
// gravado, sem título limpo), achado pelo código do produto vinculado. Antes vinha na linha
// (produto_nome), que é o nome guardado na cópia do DaVinci (a tabela de produtos de lá, como estava
// quando a cópia foi tirada): quem mudou de nome no ERP continuava com o nome antigo. Sem o produto no ERP, a célula fica vazia; o Excel mantém a fonte anterior. A coluna mostra o nome inteiro, sem "…": tem os 240px de sempre
// ou a largura do maior nome do cadastro (descLargura, product-list.js), que não muda com a busca, os
// filtros nem a página.
let anuNomesDe=null,anuNomes=new Map(),anuNomeMedida=null;
function anuNomesDoCadastro(){
 const produtos=erpProdutos();
 if(anuNomesDe!==produtos||anuNomes.size!==produtos.length){
  anuNomesDe=produtos;anuNomes=new Map(produtos.map(p=>[p.sku,p]));anuNomeMedida=null;
 }
 return anuNomes;
}
const anuProdutoNome=r=>String(anuNomesDoCadastro().get(r.produto_sku)?.name??'');
function anuNomeProdutoLargura(){
 const nomes=anuNomesDoCadastro(),linhas=anuData?.rows||null;
 if(!anuNomeMedida||anuNomeMedida.linhas!==linhas)
  anuNomeMedida={linhas,px:descLargura('anuncios',[...nomes.values()].map(p=>p.name),anuColumns.find(c=>c.key==='nome_produto').width)};
 return anuNomeMedida.px;
}
function anuText(value,cls=''){const t=value===null||value===undefined?'':String(value).trim();return `<td${cls?` class="${cls}"`:''}${anuTip(t)}>${t?esc(t):ANU_DASH}</td>`;}
// dd/mm hh:mm na hora de São Paulo (como o DaVinci mostra).
function anuWhen(v){
 const d=new Date(v);if(!v||Number.isNaN(d.getTime()))return '';
 const p=Object.fromEntries(new Intl.DateTimeFormat('pt-BR',{day:'2-digit',month:'2-digit',hour:'2-digit',minute:'2-digit',hourCycle:'h23',timeZone:'America/Sao_Paulo'}).formatToParts(d).map(x=>[x.type,x.value]));
 return `${p.day}/${p.month} ${p.hour}:${p.minute}`;
}
// M-162 item 7: a dica do Estoque anúncio pelo last_sync_status do vínculo; sem vínculo, o lido da loja.
function anuStockTip(r){
 if(r.estoque_fonte==='lido')return 'Estoque lido da conta.';
 const at=anuWhen(r.last_sync_at),em=at?` em ${at}`:'';
 switch(r.last_sync_status){
  case 'ok':return `Enviado${em}.`;
  case 'skipped':return `Envio pulado${em}: o anúncio está em revisão, pausado ou inativo na conta.`;
  case 'retryable':case 'fatal':return `Envio com erro${em}; vai tentar de novo.`;
  case 'requires_review':return `Envio esperando revisão${em}.`;
  case 'pending':return 'Ainda não enviado.';
 }
 return '';
}
const anuMark=t=>t?`<span class="lst-mark">${esc(t)}</span>`:'';
// Estoque anúncio: o número (último enviado, já limitado pelo virtual) com " · virtual" e, pulado,
// " · sem envio". Só no "Vinculado" o número abre o menu do estoque virtual (M-163 item 6).
function anuStockCell(r){
 if(anuBusy.get(r.chave_id)==='estoque')return '<td><span class="lst-mark">Gravando…</span></td>';
 const n=anuNum(r.estoque_anuncio),text=n===null?ANU_DASH:qty(n),tip=anuStockTip(r);
 const marks=(r.virtual_ligado?' · virtual':'')+(r.estoque_fonte!=='lido'&&r.last_sync_status==='skipped'?' · sem envio':'');
 const open=anuPop?.tipo==='virtual'&&anuPop.chave_id===r.chave_id,id=esc(r.chave_id);
 const number=r.situacao==='Vinculado'&&r.link_id
  ?`<button type="button" class="lst-open" data-lst-virtual="${id}" data-lst-anchor="${id}|virtual" aria-haspopup="dialog" aria-expanded="${open}" aria-label="Estoque virtual: ${esc(text)}">${esc(text)}</button>`
  :`<span>${esc(text)}</span>`;
 return `<td class="lst-stock${open?' is-open':''}"${anuTip(tip)}><span class="lst-in">${number}${anuMark(marks)}</span></td>`;
}
// Código do produto (M-163 itens 1, 4 e 5; até a M-274, "SKU do produto"): fora do "Vinculado" ("Sem vínculo", "Anúncio desativado", "Produto não encontrado", "Nada a vincular") =
// "Vincular" (ou "variações não lidas"); "Vinculado" = o SKU, que abre o mesmo menu, com " · manual" ou
// " · SKU diferente". M-359: por número, o texto é o número (dg054) e a dica, o código vinculado (dg054.ci).
function anuSkuCell(r){
 if(anuBusy.get(r.chave_id)==='sku')return '<td><span class="lst-mark">Gravando…</span></td>';
 const id=esc(r.chave_id),open=anuPop?.tipo==='vincular'&&anuPop.chave_id===r.chave_id,attrs=`data-lst-vincular="${id}" data-lst-anchor="${id}|vincular" aria-haspopup="dialog" aria-expanded="${open}"`;
 if(r.situacao!=='Vinculado'){
  if(r.variacoes_nao_lidas)return '<td title="O DaVinci ainda não leu as variações deste anúncio."><span class="lst-mark">variações não lidas</span></td>';
  return `<td${open?' class="is-open"':''}><button type="button" class="lst-link" ${attrs}>Vincular</button></td>`;
 }
 const sku=String(r.produto_sku||''),mark=r.origem==='manual'?' · manual':r.sku_diferente?' · SKU diferente':'';
 return `<td class="lst-code${open?' is-open':''}"${anuTip(r.produto_numero?sku:sku+mark)}><span class="lst-in"><button type="button" class="lst-open" ${attrs}>${esc(r.produto_numero||sku||ANU_DASH)}</button>${anuMark(mark)}</span></td>`;
}
function anuCell(c,r){
 const linked=r.situacao==='Vinculado';
 switch(c.key){
  case 'plataforma':return anuText(anuPlataformaNome(r.plataforma,r.plataforma_nome));
  case 'conta':return anuText(r.conta);
  case 'equipe':return anuText(equipeDoCadastro(r.equipe));
  case 'anuncio':return anuText(r.anuncio,'lst-code');
  case 'variacao':return anuText(r.variacao,'lst-code');
  case 'nome_anuncio':return anuText(r.nome_anuncio,'lst-name');
  case 'nome_produto':return anuText(linked?anuProdutoNome(r):'','lst-name desc-inteira');
  case 'sku_anuncio':return anuText(r.sku_anuncio,'lst-code');
  case 'sku_produto':return anuSkuCell(r);
  case 'estoque_anuncio':return anuStockCell(r);
  // M-710: Estoque produto e Estoque Flex, os números do servidor; negativo em vermelho, sem número "—" (no Estoque
  // Flex, a conta sem Flex). Flex: "Ativado" ou "Desativado", texto simples; a dica, o Flex lido na loja.
  case 'estoque_produto':case 'estoque_flex':{const n=anuNum(r[c.key]);return anuText(n===null?'':qty(n),n!==null&&n<0?'lst-neg':'');}
  case 'flex':{const t=r.flex===null||r.flex===undefined?'':String(r.flex),loja=r.flex_loja?`Hoje na loja: ${r.flex_loja}`:'';return `<td${anuTip(loja)}>${t?esc(t):ANU_DASH}</td>`;}
  // No "Nada a vincular", o motivo que o ERP deu vai escrito embaixo, em letra discreta (e na dica).
  case 'situacao':if(anuNaoSaiu.has(r.chave_id)){const m=`Não saiu: ${anuNaoSaiu.get(r.chave_id)}`;return `<td class="lst-motivo"${anuTip(m)}>${esc(r.situacao||'')}<span class="lst-mark" data-lst-nao-saiu>${esc(m)}</span></td>`;}
   return r.situacao===ANU_NADA&&r.motivo?`<td class="lst-motivo"${anuTip(`${r.motivo}.`)}>${esc(r.situacao)}<span class="lst-mark" data-lst-motivo>${esc(r.motivo)}</span></td>`:anuText(r.situacao);
 }
 return '<td></td>';
}
function anuTable(rows,cols){
 const head=cols.map(c=>`<th${c.key.startsWith('nome_')?' class="lst-name"':''} data-column="${c.key}"${ordemTh(ANU_ORDEM,c.key)}>${esc(c.label)}</th>`).join('');
 const body=!cols.length?empty(2,'Marque ao menos uma coluna no Layout.'):rows.map(r=>`<tr data-lst-row="${esc(r.chave_id)}"${anuNaoSaiu.has(r.chave_id)?' class="lst-nao-saiu"':''}>${anuMarcaCell(r)}${cols.map(c=>anuCell(c,r)).join('')}</tr>`).join('')||empty(cols.length+1,anuLoading||!anuData&&!anuError?'Carregando os anúncios…':'Nenhum anúncio nesta seleção.');
 return `<div class="p2-frame p2-list-frame lst-frame" data-lst-frame><table class="p2-grid lst-grid"><colgroup><col class="lst-col-marca">${cols.map(c=>`<col class="lst-col-${c.key}">`).join('')}</colgroup><thead><tr><th class="p2-check lst-check"></th>${head||'<th></th>'}</tr></thead><tbody>${body}</tbody></table></div>`;
}
// "Anterior" / "Próxima" (100 por página) das duas abas.
function lstPager(offset,total,size){
 const from=total?offset+1:0,to=Math.min(offset+size,total);
 return `<div class="lst-pager"><span>${qty(from)}–${qty(to)} de ${qty(total)}</span><div><button type="button" class="lst-page" data-lst-page="-1" ${offset<=0?'disabled':''}>Anterior</button><button type="button" class="lst-page" data-lst-page="1" ${offset+size>=total?'disabled':''}>Próxima</button></div></div>`;
}
function anuPager(){return lstPager(anuOffset,Number(anuData?.total||0),ANU_PAGE);}

// ─── Barra e Layout das duas abas (M-162 itens 3 e 8; a M-164 usa os mesmos) ─────────────────────
// Anúncios e Produto x Anúncio (produto-anuncio.js) desenham a barra e o Layout com as MESMAS funções
// e tratam os mesmos cliques (data-lst-…); só uma das duas está na tela por vez. O que muda fica no
// objeto da aba, que lstT() devolve (anuTab aqui, pxaTab lá):
//   escopo e barId; ordem (M-467: a que o columns segue);
//   columns [{key,label,width}] do Layout, shown(key) e set(keys,marcadas) (a escolha
//   fica neste navegador); filterNames, off ({chave: Set do que foi DESMARCADO}), options(chave) →
//   [[valor,texto]], layoutFilters ({coluna: [chaves do "Filtrar"]}) e, se a aba tiver, neutral
//   ({chave: [o desmarcado que vale como "sem filtro"]}); query() e search(texto);
//   changed() (um filtro mudou: volta à 1ª página); page(passo); excel(), excelBusy() e excelTitle;
//   retry(); minWidth() (a largura mínima da tabela, em px); filtrar() (M-710, só a aba Anúncios: o botão
//   "Filtrar" da barra, anuFiltrarMenu).
const lstT=()=>productsView==='product_ads'&&typeof pxaTab!=='undefined'?pxaTab:anuTab;
// Os desenhos e cliques daqui valem só nas duas abas de anúncios (M-256: não na Produtos, no Flex nem na
// Movimentação, que têm os seus).
const lstNaAba=()=>productsView==='listings'||productsView==='product_ads';
let anuMenu='',anuContaBusca='',anuLayoutOpen=new Set(),anuExcelBusy=false;
function lstFilterLabel(t,key){const n=t.options(key).length,on=lstChecked(t,key).length;return on<n?`${t.filterNames[key]} (${on})`:t.filterNames[key];}
function lstOptionBoxes(t,key,options){return options.map(([v,x])=>`<label><input type="checkbox" data-lst-option="${key}" value="${esc(v)}" ${t.off[key].has(v)?'':'checked'}>${esc(x)}</label>`).join('');}
// Contas, como na Tabela de Preços: um nome por conta ("atlas" vale para a atlas de todas as
// plataformas), com a busca do próprio menu; "Marcar todas · Limpar" valem para as encontradas.
function lstContaOptions(t){const q=anuContaBusca.trim().toLocaleLowerCase('pt-BR'),all=t.options('conta');return q?all.filter(([,x])=>x.toLocaleLowerCase('pt-BR').includes(q)):all;}
function lstFilterMenu(t,key){
 const open=anuMenu===key,options=key==='conta'?lstContaOptions(t):t.options(key);
 const none=key==='plataforma'?'Nenhuma plataforma com conta.':key==='conta'?(anuContaBusca.trim()?'Nenhuma conta encontrada.':'Nenhuma conta.'):'Nenhuma opção.';
 const search=key==='conta'?`<label class="lst-menu-search">${catalogBarIcons.search}<input data-lst-contas-q data-lst-focus="contas-q" value="${esc(anuContaBusca)}" placeholder="Buscar conta…" aria-label="Buscar conta" autocomplete="off"></label>`:'';
 const menu=open?`<div class="catalog-bar-menu lst-menu" data-lst-menu-box="${key}" role="group" aria-label="${t.filterNames[key]}">${search}<div class="catalog-bar-menu-head"><button type="button" data-lst-all="${key}" data-lst-scope="bar">Marcar todas</button><span aria-hidden="true">·</span><button type="button" data-lst-none="${key}" data-lst-scope="bar">Limpar</button></div><div class="catalog-bar-options">${lstOptionBoxes(t,key,options)||`<p class="catalog-bar-note">${none}</p>`}</div></div>`:'';
 return `<div class="catalog-bar-filter" data-lst-menu-wrap><button type="button" class="catalog-bar-button" data-lst-menu="${key}" aria-haspopup="true" aria-expanded="${open}">${esc(lstFilterLabel(t,key))}${catalogBarIcons.down}</button>${menu}</div>`;
}
// O botão Layout acende com qualquer "Filtrar" ligado (na aba Anúncios, também Plataforma, Contas e
// Equipes, que são os mesmos botões da barra).
const lstLayoutFiltered=t=>[...new Set(Object.values(t.layoutFilters).flat())].some(k=>lstFilterOn(t,k));
function lstLayoutBox(t,col){
 const keys=t.layoutFilters[col],label=t.columns.find(c=>c.key===col).label;
 const group=(key,i)=>{if(t.codes?.[key])return anuCodBox(key);const options=t.options(key);return `<div${i?' class="lst-layout-sep"':''} data-lst-layout-group="${key}"><div class="catalog-bar-menu-head"><button type="button" data-lst-all="${key}">Marcar todas</button><span aria-hidden="true">·</span><button type="button" data-lst-none="${key}">Limpar</button></div><div class="p2-layout-values">${lstOptionBoxes(t,key,options)||'<p class="catalog-bar-note">Nenhuma opção na lista.</p>'}</div></div>`;};
 return `<div class="p2-layout-filter" data-lst-layout-box="${col}" role="group" aria-label="Filtrar ${esc(label)}">${keys.map(group).join('')}</div>`;
}
// M-274: a caixa do Código do anúncio / Código do produto, como a do Produto modelo da aba Produtos: a busca
// ("Buscar código…"), "Marcar todas · Limpar", a lista com rolagem ("(em branco)" em primeiro, some com a busca)
// e o rodapé.
function anuCodItens(key){
 const c=anuCodigos[key],vals=[...(c.buscou?[]:[[ANU_BRANCO,'(em branco)']]),...(c.itens||[]).map(v=>[v,v])];
 return vals.map(([v,x])=>`<label><input type="checkbox" data-lst-cod="${key}" value="${esc(v)}" ${anuCodMarcado(c,v)?'checked':''}>${esc(x)}</label>`).join('');
}
function anuCodRodape(c){
 if(c.teto)return {texto:ANU_COD_TETO,erro:true};
 if(c.erro)return {texto:c.erro,erro:false};
 if(!c.itens)return {texto:'Carregando os códigos…',erro:false};
 const n=c.itens.length,q=c.buscou;
 if(!q)return {texto:c.total>n?`Mostrando ${qty(n)} de ${qty(c.total)} códigos. Digite para achar outro.`:c.total?`${plural(c.total,'código','códigos')}.`:'Nenhum código.',erro:false};
 if(!c.total)return {texto:`Nenhum código com "${q}".`,erro:false};
 return {texto:c.total>n?`Mostrando ${qty(n)} de ${qty(c.total)} códigos com "${q}".`:`${plural(c.total,'código','códigos')} com "${q}".`,erro:false};
}
function anuCodBox(key){
 const c=anuCodigos[key],f=anuCodRodape(c);
 return `<div data-lst-layout-group="${key}"><label class="lst-menu-search p2-layout-busca">${catalogBarIcons.search}<input data-lst-cod-q="${key}" data-lst-focus="cod-q-${key}" value="${esc(c.busca)}" maxlength="${LST_QUERY_MAX}" placeholder="Buscar código…" aria-label="Buscar código" autocomplete="off"></label><div class="catalog-bar-menu-head"><button type="button" data-lst-all="${key}">Marcar todas</button><span aria-hidden="true">·</span><button type="button" data-lst-none="${key}">Limpar</button></div><div class="p2-layout-values" data-lst-cod-list="${key}">${anuCodItens(key)}</div><p class="lst-cod-foot${f.erro?' is-erro':''}" data-lst-cod-foot="${key}" aria-live="polite">${esc(f.texto)}</p></div>`;
}
// Só a lista e o rodapé (a resposta do ERP, a mensagem do teto): quem digita na busca não perde o texto, o
// foco nem a rolagem. Lista de outra busca volta ao topo.
function anuCodPaint(key,{topo=false}={}){
 const box=document.querySelector(`[data-lst-layout-group="${key}"]`);if(!box)return;
 const list=box.querySelector('[data-lst-cod-list]'),foot=box.querySelector('[data-lst-cod-foot]'),a=document.activeElement;
 const focado=list&&a&&list.contains(a)&&a.matches?.('[data-lst-cod]')?a.value:null;
 if(list){const top=list.scrollTop;list.innerHTML=anuCodItens(key);list.scrollTop=topo?0:top;if(focado!==null)list.querySelector(`[data-lst-cod][value="${anuSel(focado)}"]`)?.focus();}
 if(foot){const f=anuCodRodape(anuCodigos[key]);foot.textContent=f.texto;foot.classList.toggle('is-erro',f.erro);}
}
async function anuCodLer(key){
 const c=anuCodigos[key],q=c.busca.trim(),seq=++c.seq;clearTimeout(c.timer);
 let d=null,erro='';
 try{
  const p=anuPorNumero(new URLSearchParams({coluna:ANU_COD_COLUNA[key],q,limite:'50'}));
  const r=await fetch(anuRota('codigos')+'?'+p,{headers:{Accept:'application/json'}});d=await r.json().catch(()=>null);
  if(!r.ok||!d||!Array.isArray(d.itens))throw new Error(d?.message||d?.detail?.message||(typeof d?.detail==='string'?d.detail:'')||'Não foi possível ler os códigos.');
 }catch(e){erro=e?.message||'Não foi possível ler os códigos.';d=null;}
 if(c.seq!==seq)return;
 c.erro=erro;
 const outra=!!d&&q!==c.buscou;
 if(d){c.itens=d.itens.map(String);c.total=Number(d.total??d.itens.length);c.em_branco=Number(d.em_branco||0);c.buscou=q;}
 else if(!c.itens)c.itens=[];
 anuCodPaint(key,{topo:outra});
}
// Abrir a caixa: a busca vazia e a lista do começo (as marcas ficam).
function anuCodAbrir(key){const c=anuCodigos[key];clearTimeout(c.timer);Object.assign(c,{busca:'',buscou:'',itens:null,total:0,em_branco:0,erro:'',teto:false});c.seq++;}
// Uma mudança das marcas: com mais de 4.000 letras não entra (a caixinha volta e o rodapé avisa em vermelho).
function anuCodAplicar(key,novo,focus){
 const c=anuCodigos[key];
 if(anuCodTexto(novo.lista).length>ANU_COD_MAX){c.teto=true;anuCodPaint(key);return false;}
 c.modo=novo.modo;c.lista=novo.lista;c.teto=false;
 lstFilterChanged(anuTab,focus);return true;
}
function anuCodMarcar(key,value,checked){
 const c=anuCodigos[key],k=anuNorm(value),lista=new Set(c.lista);
 if((c.modo==='so')===checked)lista.add(k);else lista.delete(k);
 return anuCodAplicar(key,{modo:c.modo,lista},anuOpt('data-lst-cod',key,value));
}
// Sem busca: "Marcar todas" = o começo e "Limpar" = só os marcados, nenhum (nenhuma linha). Com busca, valem
// só para os códigos da caixa.
function anuCodTodos(key,on){
 const c=anuCodigos[key];let novo;
 if(!c.buscou)novo=on?{modo:'menos',lista:new Set()}:{modo:'so',lista:new Set()};
 else{const lista=new Set(c.lista);for(const v of c.itens||[]){const k=anuNorm(v);if((c.modo==='so')===on)lista.add(k);else lista.delete(k);}novo={modo:c.modo,lista};}
 return anuCodAplicar(key,novo,anuOpt(on?'data-lst-all':'data-lst-none',key));
}
// Layout: "Marcar todas · Limpar" (só as colunas), as colunas da aba e o "Filtrar" nas que têm filtro
// (Anúncios, item 8: as 12 colunas e o "Filtrar" nas seis do pedido; M-274: e nas duas de código, oito).
function lstLayoutMenu(t){
 const open=anuMenu==='layout';
 const row=c=>{
  const keys=t.layoutFilters[c.key],on=!!keys&&keys.some(k=>lstFilterOn(t,k)),expanded=!!keys&&anuLayoutOpen.has(c.key);
  const link=keys?`<button type="button" class="p2-layout-link${on?' is-on':''}" data-lst-layout-filter="${c.key}" aria-expanded="${expanded}" aria-label="${on?'Filtro ligado':'Filtrar'}: ${esc(c.label)}">${on?'Filtro ligado':'Filtrar'}</button>`:'';
  return `<div class="p2-layout-row" data-lst-layout-row="${c.key}">${ordemAlca(t.ordem,c.key)}<label><input type="checkbox" data-lst-column="${c.key}" ${t.shown(c.key)?'checked':''}>${esc(c.label)}</label>${link}</div>${expanded?lstLayoutBox(t,c.key):''}`;
 };
 const menu=open?`<div class="catalog-bar-menu p2-layout-menu lst-menu" data-lst-menu-box="layout" role="group" aria-label="Layout"><div class="catalog-bar-menu-head"><button type="button" data-lst-layout-all>Marcar todas</button><span aria-hidden="true">·</span><button type="button" data-lst-layout-none>Limpar</button>${ordemOriginal(t.ordem)}</div><div class="p2-layout-options">${t.columns.map(row).join('')}</div></div>`:'';
 return `<div class="catalog-bar-filter" data-lst-menu-wrap><button type="button" class="catalog-bar-button${lstLayoutFiltered(t)?' is-filtered':''}" data-lst-menu="layout" aria-haspopup="true" aria-expanded="${open}" title="Escolher as colunas que a lista mostra">Layout${catalogBarIcons.down}</button>${menu}</div>`;
}
// M-710 item 6 (10/12/2026): o "Filtrar" da aba Anúncios — os grupos ESTOQUE FLEX (Com estoque, Sem Flex, Zerado) e
// FLEX (Ativado, Desativado, Sem Flex), em A–Z, com caixinhas e um "Marcar todas · Limpar" para os dois. É o mesmo
// estado do "Filtrar" das colunas Estoque Flex e Flex no Layout (anuOff); ligado, o botão fica cheio da cor do tema
// (.is-filtered). Só para quem vê o Flex: sem os grupos, sem o botão.
function anuFiltrarMenu(){
 if(!anuFlexVe())return '';
 const open=anuMenu==='filtrar',on=ANU_FLEX_FILTROS.some(anuFilterOn);
 const grupo=key=>`<div class="lst-menu-grupo" data-lst-filtrar-grupo="${key}">${esc(anuFilterNames[key])}</div>${lstOptionBoxes(anuTab,key,anuOptions(key))}`;
 const menu=open?`<div class="catalog-bar-menu lst-menu lst-filtrar" data-lst-menu-box="filtrar" role="group" aria-label="Filtrar"><div class="catalog-bar-menu-head"><button type="button" data-lst-filtrar-all>Marcar todas</button><span aria-hidden="true">·</span><button type="button" data-lst-filtrar-none>Limpar</button></div><div class="catalog-bar-options">${ANU_FLEX_FILTROS.map(grupo).join('')}</div></div>`:'';
 return `<div class="catalog-bar-filter" data-lst-menu-wrap><button type="button" class="catalog-bar-button${on?' is-filtered':''}" data-lst-menu="filtrar" aria-haspopup="true" aria-expanded="${open}">Filtrar${catalogBarIcons.down}</button>${menu}</div>`;
}
// ─── M-1113 (18/12/2026): o botão "Flex" da aba Anúncios ─────────────────────────────────────────────────────────
// Pedido do dono: "coloque dentro da tabela Estoque › Anúncios um Botão chamado flex. Nesse botão tem que existir uma
// forma de desligar o flex das tags". Logo depois do "Atualizar", só nesta aba (o gancho anuTab.flex; a Produto x
// Anúncio usa a mesma barra e não o tem). Aparece pela resposta de GET /api/flex/tags (M-1112): o DaVinci responde 404
// a quem não vê o Flex; para quem entra na consulta com as abas de anúncios, nivel.js deixa só essa leitura sair. Com
// alguma tag desligada fica cheio da cor do tema (.is-filtered). A janela "Flex": uma linha por tag (A–Z), o
// interruptor só para administrador (pode_mudar; os outros o veem travado), as confirmações e o andamento do trabalho
// ("Desligando… N de M"), relido a cada 10 s com a janela aberta. Quem manda é a rota (PUT /api/flex/tags/{tag_id}:
// só administrador), que confere de novo.
const ANU_FLEX_RELER_MS=10000;
const ANU_FLEX_TOPO='O Flex fica ligado em todo anúncio com saldo no armazém da conta. A cada 1 hora o sistema confere as lojas e liga de novo o que estiver desligado. Só desliga com saldo 0 ou quando a tag é desligada aqui.';
const ANU_FLEX_RODAPE='As tags e contas vêm de Cadastros › Contas, coluna Flex. Só administrador liga ou desliga.';
const ANU_FLEX_NAO_CONTROLA='O sistema ainda não liga nem desliga pelo saldo nestas contas.';
let anuFlex={state:'',dados:null,erroEm:0,promise:null};
let anuFlexJanela=null;
const anuFlexN=n=>Number(n||0).toLocaleString('pt-BR');
const anuFlexMarca=d=>`${d?.tags?.length?'1':'0'}${(d?.tags||[]).some(t=>!t.ligado)?'1':'0'}`;
// A leitura e a gravação daqui não dependem do flex-tab.js (há telas que carregam só parte dos arquivos): o mesmo
// pedido do fxApi, com o erro do DaVinci em e.status/e.detail.
async function anuFlexApi(url,{method='GET',body}={}){
 const r=await fetch(url,{method,credentials:'same-origin',headers:{Accept:'application/json',...(body!==undefined?{'Content-Type':'application/json'}:{})},body:body!==undefined?JSON.stringify(body):undefined});
 let d=null;try{d=await r.json();}catch(_){}
 if(!r.ok){const e=new Error(String(r.status));e.status=r.status;e.detail=d&&typeof d==='object'?d.detail:null;throw e;}
 return d;
}
const anuFlexErro=e=>{const det=e?.detail&&typeof e.detail==='object'&&!Array.isArray(e.detail)?e.detail:null;const c=Array.isArray(e?.detail)?'formulario':det?.code||null;return c==='so_admin'?'Só administrador liga ou desliga o Flex.':det?.detalhe||c||(e?.status?`erro ${e.status}`:'Sem resposta do DaVinci. Tente de novo.');};
function anuFlexLer(){
 if(anuFlex.state==='loading')return anuFlex.promise;
 const antes=anuFlex.state==='ok'?anuFlexMarca(anuFlex.dados):'';
 anuFlex={...anuFlex,state:'loading'};
 anuFlex.promise=anuFlexApi('/api/flex/tags')
  .then(d=>{anuFlex={state:'ok',dados:d,erroEm:0,promise:null};})
  .catch(e=>{anuFlex={state:e?.status===404||e?.status===403?'sem':'erro',dados:anuFlex.dados,erroEm:Date.now(),promise:null};})
  .finally(()=>{
   // A barra só é redesenhada quando o botão muda (aparece, some ou troca de cor).
   const agora=anuFlex.state==='ok'?anuFlexMarca(anuFlex.dados):'';
   if(agora!==antes&&anuOnTab())anuRender();
   anuFlexDesenhar();
  });
 return anuFlex.promise;
}
function anuFlexBotao(){
 if(!anuFlex.state||anuFlex.state==='erro'&&Date.now()-anuFlex.erroEm>60000)anuFlexLer();
 const d=anuFlex.state==='sem'?null:anuFlex.dados;
 if(!d)return '';
 const off=(d.tags||[]).some(t=>!t.ligado);
 return `<button type="button" class="catalog-bar-button${off?' is-filtered':''}" data-anu-flex aria-haspopup="dialog" title="${off?'Há tag com o Flex desligado':'Ligar e desligar o Flex por tag'}">Flex</button>`;
}
// "por FULANO em dd/mm às hh:mm" (o horário de Brasília, como o resto da tela). A data é lida aqui mesmo (revisão de
// 18/12/2026: o fxData mora no flex-tab.js, que nem toda página carrega).
const anuFlexData=iso=>{if(!iso)return null;const d=new Date(iso);return Number.isNaN(d.getTime())?null:d;};
function anuFlexQuando(iso){
 const d=anuFlexData(iso);if(!d)return '';
 const p=k=>d.toLocaleString('pt-BR',{timeZone:'America/Sao_Paulo',...k});
 return `${p({day:'2-digit',month:'2-digit'})} às ${p({hour:'2-digit',minute:'2-digit',hour12:false})}`;
}
// "o Mercado Livre recusa ligar" / "a Shopee recusa ligar" / os dois.
function anuFlexQuemRecusa(plats){
 const art=p=>p==='Shopee'?`a ${p}`:`o ${p}`,l=(plats||[]).filter(Boolean);
 if(!l.length)return 'a loja recusa ligar';
 return l.length===1?`${art(l[0])} recusa ligar`:`${l.map(art).join(' e ')} recusam ligar`;
}
function anuFlexNaLoja(t){
 const linhas=[];
 const n=(v,um,muitos)=>`${anuFlexN(v)} ${Number(v)===1?um:muitos}`;
 if(t.ligados>0)linhas.push(`<div data-anu-flex-ligados>${n(t.ligados,'ligado','ligados')}</div>`);
 if(t.desligados_com_saldo>0)linhas.push(`<div class="anu-flex-laranja" data-anu-flex-com-saldo>${n(t.desligados_com_saldo,'desligado com saldo','desligados com saldo')}<small>${t.ligado?'ligam na próxima varredura':'ligam quando a tag for ligada'}</small></div>`);
 if(t.nao_autorizados>0)linhas.push(`<div class="anu-flex-vermelho" data-anu-flex-nao-autorizados>${n(t.nao_autorizados,'não autorizado','não autorizados')}<small>${esc(anuFlexQuemRecusa(t.nao_autorizados_plataformas))}</small></div>`);
 if(t.religados_30d>0)linhas.push(`<div class="anu-flex-cinza" data-anu-flex-religados>${n(t.religados_30d,'religado em 30 dias','religados em 30 dias')}</div>`);
 const fora=(t.contas||[]).filter(c=>!c.controla);
 if(fora.length)linhas.push(`<div class="anu-flex-laranja" data-anu-flex-nao-controla>${fora.length===(t.contas||[]).length?esc(ANU_FLEX_NAO_CONTROLA):`O sistema ainda não liga nem desliga pelo saldo em: ${esc(fora.map(c=>c.conta).join(', '))}.`}</div>`);
 return linhas.join('')||'<span class="anu-flex-cinza">—</span>';
}
// O andamento do trabalho: "Desligando… N de M"; sem o total ainda (o job conferindo as contas), só "Desligando…".
function anuFlexAndamento(a){
 const txt=a.acao==='ligar'?'Ligando…':'Desligando…';
 return Number(a.total)>0?`${txt} ${anuFlexN(a.feitos)} de ${anuFlexN(a.total)}`:txt;
}
function anuFlexLinha(t,pode){
 const j=anuFlexJanela,id=String(t.tag_id),ocupada=j?.ocupada===id;
 const contas=(t.contas_por_plataforma||[]).map(p=>`<div>${esc(p.plataforma)}: ${esc((p.contas||[]).join(', '))}</div>`).join('')||'—';
 const anda=t.andamento?`<div class="anu-flex-anda" data-anu-flex-andamento>${anuFlexAndamento(t.andamento)}</div>`:'';
 // Revisão de 18/12/2026: o que o último Ligar não conseguiu voltar (a tag ligada, nenhum trabalho rodando). Quem pode
 // mudar tenta de novo (o PUT ligado=true com a tag já ligada põe o job de ligar outra vez).
 const nv=Number(t.nao_voltaram)||0;
 const naoVoltaram=t.ligado&&!t.andamento&&nv>0?`<div class="anu-flex-laranja" data-anu-flex-nao-voltaram>${anuFlexN(nv)} ${nv===1?'não voltou':'não voltaram'}${pode?` <button type="button" class="anu-flex-link" data-anu-flex-tentar="${esc(id)}"${ocupada?' disabled':''}>Tentar de novo</button>`:''}</div>`:'';
 const quem=!t.ligado&&(t.desligada_por||t.desligada_em)?`<div class="anu-flex-cinza" data-anu-flex-quem>por ${esc(t.desligada_por||'—')}${t.desligada_em?` em ${esc(anuFlexQuando(t.desligada_em))}`:''}</div>`:'';
 const trava=!pode||ocupada;
 const dica=pode?'':' title="Só administrador liga ou desliga"';
 const chave=`<label class="product-switch anu-flex-chave${trava?' is-apagado':''}"${dica}><span><input type="checkbox" data-anu-flex-tag="${esc(id)}" aria-label="Flex da tag ${esc(t.tag)}"${t.ligado?' checked':''}${trava?' disabled':''}${ocupada?' aria-busy="true"':''}><i></i><small>${t.ligado?'Ligado':'Desligado'}</small></span></label>`;
 return `<tr data-anu-flex-linha="${esc(id)}"><td class="anu-flex-tag">${esc(t.tag)}</td><td>${contas}</td><td>${anuFlexNaLoja(t)}</td><td>${chave}${quem}${anda}${naoVoltaram}</td></tr>`;
}
function anuFlexDesenhar(){
 const j=anuFlexJanela;if(!j||!j.dialog.isConnected)return;
 const d=anuFlex.dados,corpo=j.dialog.querySelector('[data-anu-flex-corpo]');
 if(!d){corpo.innerHTML=`<p class="anu-flex-cinza">${anuFlex.state==='erro'?'Não deu para ler o Flex agora. Tente de novo em instantes.':'Carregando…'}</p>`;return;}
 const tags=[...(d.tags||[])].sort((a,b)=>String(a.tag).localeCompare(String(b.tag),'pt-BR'));
 corpo.innerHTML=tags.length?`<table class="pm-fin-tabela anu-flex-tabela"><thead><tr><th>Tag</th><th>Contas</th><th>Na loja agora</th><th>Flex</th></tr></thead><tbody>${tags.map(t=>anuFlexLinha(t,d.pode_mudar===true)).join('')}</tbody></table>`:'<p class="anu-flex-cinza">Nenhuma conta tem tag na coluna Flex de Cadastros › Contas.</p>';
 const erro=j.dialog.querySelector('[data-anu-flex-erro]');erro.textContent=j.erro||'';erro.hidden=!j.erro;
}
function anuFlexAbrir(){
 anuFlexFechar();
 const d=openProductDialog('anu-flex','Flex',`<button type="button" class="pm-fin-x" data-anu-flex-fechar aria-label="Fechar" title="Fechar">×</button><p class="anu-flex-topo">${esc(ANU_FLEX_TOPO)}</p><div class="anu-flex-corpo" data-anu-flex-corpo></div><p class="p2-dialog-error" role="alert" data-anu-flex-erro hidden></p><p class="anu-flex-rodape">${esc(ANU_FLEX_RODAPE)}</p><div class="form-footer"><button type="button" class="secondary" data-anu-flex-fechar>Fechar</button></div>`);
 d.classList.add('pm-fin-dialog','anu-flex-dialog');d.tabIndex=-1;
 const j={dialog:d,erro:'',ocupada:null,timer:null};anuFlexJanela=j;
 d.addEventListener('click',e=>{
  if(e.target.closest('[data-anu-flex-fechar]')){anuFlexFechar();return;}
  const tentar=e.target.closest('[data-anu-flex-tentar]');if(tentar&&!tentar.disabled)anuFlexTentar(tentar.dataset.anuFlexTentar);
 });
 d.addEventListener('change',e=>{const inp=e.target.closest('[data-anu-flex-tag]');if(inp)anuFlexMudar(inp.dataset.anuFlexTag,inp.checked);});
 d.addEventListener('close',()=>{if(anuFlexJanela===j)anuFlexFechar();});
 // Relê a cada 10 s enquanto a janela está aberta e há trabalho rodando (o andamento de cada tag).
 j.timer=setInterval(()=>{if(!d.isConnected){anuFlexFechar();return;}if((anuFlex.dados?.tags||[]).some(t=>t.andamento))anuFlexLer();},ANU_FLEX_RELER_MS);
 anuFlexDesenhar();anuFlexLer();
 d.focus();
}
function anuFlexFechar(){
 const j=anuFlexJanela;if(!j)return;anuFlexJanela=null;clearInterval(j.timer);
 if(j.dialog.isConnected){if(typeof j.dialog.close==='function'&&j.dialog.open)j.dialog.close();else j.dialog.remove();}
}
// A confirmação (título, texto, "Voltar" e o botão do pedido): resolve true só no botão de confirmar.
function anuFlexConfirmar(titulo,corpoHtml,ok,perigo){
 return new Promise(resolve=>{
  const d=openProductDialog('anu-flex-confirma',esc(titulo),`<div class="anu-flex-confirma">${corpoHtml}<div class="form-footer"><button type="button" class="secondary" data-anu-flex-nao>Voltar</button><button type="button"${perigo?' class="danger"':''} data-anu-flex-sim>${esc(ok)}</button></div></div>`);
  d.classList.add('anu-flex-confirma-dialog');
  let feito=false;const fim=v=>{if(feito)return;feito=true;if(d.isConnected){if(typeof d.close==='function'&&d.open)d.close();else d.remove();}resolve(v);};
  d.querySelector('[data-anu-flex-sim]').addEventListener('click',()=>fim(true));
  d.querySelector('[data-anu-flex-nao]').addEventListener('click',()=>fim(false));
  d.addEventListener('close',()=>fim(false));
  d.querySelector('[data-anu-flex-nao]').focus();
 });
}
// O PUT da tag (ligar, desligar ou o "Tentar de novo"): a resposta traz a lista nova. Erro: a mensagem do servidor na
// própria janela e a lista relida do servidor (revisão de 18/12/2026: no 503 a tag já mudou lá — a fila é que não
// pegou —, então desvirar o interruptor mostrava o contrário do real).
async function anuFlexEnviar(j,id,ligar,antesDados=anuFlex.dados){
 const antes=anuFlexMarca(antesDados);
 j.erro='';j.ocupada=String(id);
 anuFlexDesenhar();
 try{
  const d=await anuFlexApi(`/api/flex/tags/${encodeURIComponent(id)}`,{method:'PUT',body:{ligado:ligar}});
  anuFlex={state:'ok',dados:d,erroEm:0,promise:null};
 }catch(e){
  j.erro=anuFlexErro(e);
  if(anuFlexJanela===j)j.ocupada=null;
  await anuFlexLer();
  // Sem resposta nem na releitura: a janela volta como estava antes do clique.
  if(anuFlex.state!=='ok')anuFlex.dados=antesDados;
 }finally{
  if(anuFlexJanela===j)j.ocupada=null;
  anuFlexDesenhar();
  // O botão da barra troca de cor quando a primeira tag desliga ou a última liga.
  if(anuFlexMarca(anuFlex.dados)!==antes&&anuOnTab())anuRender();
 }
}
// "Tentar de novo" (o que não voltou no último Ligar): sem confirmação — é ligar de novo o que já devia estar ligado.
function anuFlexTentar(id){
 const j=anuFlexJanela;if(!j||j.ocupada)return;
 return anuFlexEnviar(j,id,true);
}
async function anuFlexMudar(id,ligar){
 const j=anuFlexJanela,t=(anuFlex.dados?.tags||[]).find(x=>String(x.tag_id)===String(id));
 if(!j||!t||j.ocupada){anuFlexDesenhar();return;}
 const contas=(t.contas_por_plataforma||[]).map(p=>`<li>${esc(p.plataforma)}: ${esc((p.contas||[]).join(', '))}</li>`).join('');
 const sim=ligar
  ?await anuFlexConfirmar(`Ligar o Flex da tag ${t.tag}?`,`<p>O sistema liga de novo o Flex dos anúncios com saldo no ${esc(t.tag)}.</p>`,`Ligar o Flex da ${t.tag}`,false)
  :await anuFlexConfirmar(`Desligar o Flex da tag ${t.tag}?`,`<p>O sistema desliga o Flex de ${anuFlexN(t.ligados)} ${Number(t.ligados)===1?'anúncio ligado':'anúncios ligados'} nas contas:</p><ul class="anu-flex-contas">${contas}</ul><p>Enquanto estiver desligado aqui, o sistema não liga de novo, e desliga outra vez se alguém ligar na conta.</p>`,`Desligar o Flex da ${t.tag}`,true);
 if(anuFlexJanela!==j)return;
 if(!sim){anuFlexDesenhar();return;}  // o interruptor volta como estava
 // O interruptor muda na hora; a resposta traz a lista nova (com o andamento).
 const antesDados=anuFlex.dados;
 anuFlex.dados={...anuFlex.dados,tags:anuFlex.dados.tags.map(x=>String(x.tag_id)===String(id)?{...x,ligado:ligar}:x)};
 await anuFlexEnviar(j,id,ligar,antesDados);
}
document.addEventListener('click',e=>{
 if(!e.target.closest?.('[data-anu-flex]')||!anuOnTab())return;
 anuCloseAll();anuFlexAbrir();
});
// A barra: Buscar | Plataforma | Contas | Equipes | Filtrar (M-710, só a aba Anúncios: t.filtrar) | Layout | Excel |
// Atualizar | Flex (M-1113, só a aba Anúncios: t.flex) | contador. `atualizar` é o atualizarBotao(escopo, contas visíveis da aba). A busca vai até 300 letras, o
// mesmo que o ERP aceita (o nome do anúncio inteiro, colado da coluna, cabe: o maior do DaVinci tem 189).
const LST_QUERY_MAX=300;
// Os filtros-botão da barra: Plataforma, Contas e Equipes na aba Anúncios; a aba pode dizer os seus (barFilters:
// a Produto x Anúncio não tem o Equipes, M-810).
const LST_BAR_FILTERS=['plataforma','conta','equipe'];
function lstBar(t,count,atualizar){
 return `<form id="${t.barId}" class="catalog-bar" role="search" data-lst-bar><label class="catalog-bar-search">${catalogBarIcons.search}<input name="query" data-lst-focus="q" value="${esc(t.query())}" maxlength="${LST_QUERY_MAX}" placeholder="Buscar por SKU ou descrição..." aria-label="Buscar por SKU ou descrição" autocomplete="off"></label>${(t.barFilters||LST_BAR_FILTERS).map(k=>lstFilterMenu(t,k)).join('')}${t.filtrar?.()||''}${lstLayoutMenu(t)}<button type="button" class="catalog-bar-button" data-lst-excel ${t.excelBusy()?'disabled':''} title="${esc(t.excelTitle)}">${catalogBarIcons.download}Excel</button>${atualizar}${t.flex?.()||''}${t.fim?t.fim(count):`<div class="catalog-bar-end"><span class="catalog-bar-count" data-lst-count>${count}</span></div>`}</form>`;
}
function lstFilterChanged(t,focus){t.changed();anuRender();anuRefocus(focus);}
// A aba Anúncios no formato de lstT().
const anuTab={
 escopo:'anuncios',barId:'anuncios-bar',ordem:ANU_ORDEM,get columns(){return ordemLista(ANU_ORDEM);},filterNames:anuFilterNames,layoutFilters:anuLayoutFilters,off:anuOff,neutral:ANU_NEUTRO,codes:anuCodigos,
 options:anuOptions,shown:anuColumnShown,set:anuColumnSet,filtrar:anuFiltrarMenu,flex:anuFlexBotao,fim:count=>anuMarcaFim(count),
 query:()=>anuQuery,search(value){anuQuery=value;anuOffset=0;anuMarcaLimpar();if(anuOnTab())anuRender();},
 changed(){anuOffset=0;anuMarcaLimpar();},page(step){anuOffset=Math.max(0,anuOffset+ANU_PAGE*step);},
 excel:()=>anuExcel(),excelBusy:()=>anuExcelBusy,excelTitle:'Baixar a lista inteira como está (Layout, filtros e busca)',
 retry(){anuKey=null;anuError='';},minWidth:()=>{const cols=anuVisibleColumns();return cols.length?ANU_MARCA_PX+cols.reduce((n,c)=>n+(c.key==='nome_produto'?anuNomeProdutoLargura():c.width),0):0;},
 ajustar(table){const col=table.querySelector('col.lst-col-nome_produto');if(col)col.style.width=`${anuNomeProdutoLargura()}px`;},
};
function anuBar(){
 const count=anuData||anuError?plural(Math.max(0,Number(anuData?.total||0)-anuSairamNaPagina()),'anúncio','anúncios'):'Carregando…';
 return lstBar(anuTab,count,atualizarBotao('anuncios',anuData?.contas_visiveis));
}
// Os "Produto não encontrado" e "Nada a vincular" que a busca e os outros filtros trariam, fora da lista enquanto a
// Situação não filtra (M-812: até 12/12, só o "Nada a vincular"). "Mostrar" deixa só esses dois marcados na
// Situação; aí a mesma linha diz o que a lista mostra e "Voltar à lista" devolve a Situação ao de sempre (o
// "Filtrar" dela no Layout também muda). O ERP diz quantos de cada (fora_por_situacao); sem isso, só o total.
const anuSoFora=()=>[...anuChecked('situacao')].sort().join()===[...ANU_NEUTRO.situacao].sort().join();
function anuForaPartes(d){
 const por=d?.fora_por_situacao,n=Number(d?.fora_da_lista||0);
 if(!por||typeof por!=='object')return `${plural(n,'anúncio','anúncios')} ${n===1?'está':'estão'} fora da lista (produto não encontrado ou nada a vincular)`;
 const a=Number(por[ANU_NAO_ENCONTRADO_CHAVE]||0),b=Number(por[ANU_NADA_CHAVE]||0);
 const partes=[a?`${plural(a,'anúncio','anúncios')} com produto não encontrado`:'',b?`${plural(b,'anúncio','anúncios')} sem nada a vincular`:''].filter(Boolean);
 return `${partes.join(' e ')} ${a+b===1?'está':'estão'} fora da lista`;
}
function anuFora(){
 if(anuSoFora())return '<p class="lst-fora" role="note" data-lst-so-fora>Mostrando só os anúncios com produto não encontrado ou sem nada a vincular · <button type="button" class="lst-link" data-lst-fora-voltar>Voltar à lista</button></p>';
 const n=anuFilterOn('situacao')?0:Number(anuData?.fora_da_lista||0);
 return n>0?`<p class="lst-fora" role="note" data-lst-fora>${esc(anuForaPartes(anuData))} · <button type="button" class="lst-link" data-lst-fora-mostrar>Mostrar</button></p>`:'';
}
function anuForaMostrar(){
 anuOff.situacao=new Set(ANU_SITUACOES.map(([v])=>v).filter(v=>!ANU_NEUTRO.situacao.includes(v)));
 lstFilterChanged(anuTab,'[data-lst-fora-voltar]');
}
// A linha do "Mostrar" só volta com a resposta do ERP: até lá o foco fica no Layout.
function anuForaVoltar(){
 anuOff.situacao=new Set(ANU_NEUTRO.situacao);
 lstFilterChanged(anuTab,anuOpt('data-lst-menu','layout'));
}
function listingsPage(){
 anuLeveGarantir();anuEnsure();anuVincularAoAbrir();
 const d=anuData,cols=anuVisibleColumns();
 const aviso=d?.copia?.aviso?`<p class="lst-aviso" role="note">${esc(d.copia.aviso)}</p>`:'';
 const erro=anuError?`<p class="lst-erro" role="alert">${esc(anuError)} <button type="button" class="lst-link" data-lst-retry>Tentar de novo</button></p>`:'';
 return `<section class="native-list anuncios-list">${anuBar()}${atualizarFaixa('anuncios')}${anuFora()}${aviso}${erro}${anuTable(anuRows(),cols)}${anuPager()}${anuPopHtml()}</section>`;
}

// ─── M-813 (13/12/2026): marcar e excluir anúncios, só do DaVinci, com lixeira ──────────────────────
// A 1ª coluna (32px, cabeçalho vazio) tem a caixinha de cada linha; o fim da barra, como na aba Produtos:
// "Selecionar todos" (marca as linhas que a página mostra, o contrato da M-550), a lixeira "Excluir
// selecionados" (apagada sem nada marcado) e "N anúncios · N selecionados" com o × que limpa. A marcação
// vale entre as páginas e sai com a busca, um filtro ou o Atualizar. Excluir tira o anúncio SÓ do DaVinci
// (a loja não muda) e o leva à lixeira do DaVinci, de onde a janela "Lixeira" o restaura. Até 1.000 por
// vez; não é tudo ou nada: o recusado continua marcado, com o motivo embaixo da Situação. Quem pode: quem
// exclui produto na aba Produtos (o nível completo do ERP); no nível de consulta as caixinhas ficam
// apagadas. A linha que saiu some na hora e a cópia do DaVinci é relida; até a cópia nova chegar, ela
// continua escondida (anuSairam, como a sobreposição do anuOverlay).
const ANU_LIX_ROTAS={excluir:'/api/anuncios-lixeira/excluir-varios',lixeira:'/api/anuncios-lixeira',restaurar:'/api/anuncios-lixeira/restaurar-varios'};
const ANU_MARCA_PX=32,ANU_LIX_MAX=1000,ANU_LIX_SO_ADMIN='Só quem pode excluir produto na aba Produtos (administrador) exclui anúncios.';
const anuMarcados=new Map(),anuNaoSaiu=new Map(),anuSairam=new Map();
const anuPodeExcluir=()=>!anuLeve();
function anuMarcar(chaves,on){
 for(const chave of chaves){
  if(on){const r=anuRowOf(chave);anuMarcados.set(chave,r?{chave_id:chave,anuncio:r.anuncio,variacao:r.variacao,conta:r.conta,plataforma:anuPlataformaNome(r.plataforma,r.plataforma_nome),situacao:r.situacao}:anuMarcados.get(chave)||{chave_id:chave});}
  else{anuMarcados.delete(chave);anuNaoSaiu.delete(chave);}
 }
}
function anuMarcaLimpar(){anuMarcados.clear();anuNaoSaiu.clear();}
function anuSairamPrune(captured){
 const t=Date.parse(captured||'');if(!t)return;
 for(const [chave,o] of anuSairam)if(captured!==o.copia&&t>o.at)anuSairam.delete(chave);
}
const anuSairamNaPagina=()=>(anuData?.rows||[]).filter(r=>anuSairam.has(r.chave_id)).length;
function anuMarcaCell(r){
 const pode=anuPodeExcluir(),nome=[r.anuncio,r.variacao].filter(v=>v!==null&&v!==undefined&&String(v).trim()).join(' · ');
 return `<td class="p2-check lst-check"><input type="checkbox" data-lst-marca="${esc(r.chave_id)}" ${anuMarcados.has(r.chave_id)?'checked':''} ${pode?'':'disabled'} aria-label="Marcar ${esc(nome||'o anúncio')}"${pode?'':` title="${esc(ANU_LIX_SO_ADMIN)}"`}></td>`;
}
function anuMarcaFim(count){
 const pode=anuPodeExcluir(),rows=anuRows(),n=anuMarcados.size,all=pode&&rows.length>0&&rows.every(r=>anuMarcados.has(r.chave_id));
 const dica=pode?'':` title="${esc(ANU_LIX_SO_ADMIN)}"`;
 const lixeira=pode?'<button type="button" class="catalog-bar-button" data-lst-lixeira title="Os anúncios excluídos: restaurar">Lixeira</button>':'';
 return `<div class="catalog-bar-end"><label class="catalog-bar-check"${dica}><input type="checkbox" data-lst-marca-todos ${all?'checked':''} ${pode&&rows.length?'':'disabled'}>Selecionar todos</label><button type="button" class="catalog-bar-button catalog-bar-icon" data-lst-excluir ${pode&&n?'':'disabled'} aria-label="Excluir selecionados" title="${esc(pode?'Excluir selecionados':ANU_LIX_SO_ADMIN)}">${catalogBarIcons.trash}</button>${lixeira}<span class="catalog-bar-count" data-lst-count>${count} · ${plural(n,'selecionado','selecionados')}${n?'<button type="button" data-lst-marca-limpar aria-label="Limpar seleção" title="Limpar seleção">×</button>':''}</span></div>`;
}
// A janela: confere (so_conferir: o que é vinculado e o que não pode sair), pergunta e exclui só os que podem.
let anuLix=null;
const ANU_LIX_CANCELAR='<button type="button" class="secondary" data-dialog-close>Cancelar</button>';
const anuLixNome=x=>{const m=anuMarcados.get(x.id)||{},v=m.variacao!==null&&m.variacao!==undefined&&String(m.variacao).trim()?` · ${m.variacao}`:'';return m.anuncio?`${m.anuncio}${v}`:String(x.nome||x.id||'');};
function anuLixRecusas(lista,titulo){
 if(!lista.length)return '';
 return `<p>${titulo}</p>${lixTabela([['Anúncio'],['Conta'],['Motivo']],lista.map(x=>[esc(anuLixNome(x)),lixVazio(anuMarcados.get(x.id)?.conta),lixVazio(x.motivo)]))}`;
}
function anuLixMostra(html,busy=false){
 const dialog=anuLix?.dialog;if(!dialog?.isConnected)return false;
 dialog.dataset.busy=busy?'1':'0';dialog.querySelector('[data-lst-lix-corpo]').innerHTML=html;return true;
}
function anuLixPergunta(){
 const {pode,vinculados,recusados}=anuLix,n=pode.length;
 if(!n)return `${anuLixRecusas(recusados,'Nenhum dos marcados pode ser excluído:')}${lixBotoes('<button type="button" data-dialog-close>Fechar</button>')}`;
 const vinc=vinculados?`<p data-lst-lix-vinculados>${vinculados===1?'1 deles está vinculado: o DaVinci para de mandar estoque para ele.':`${qty(vinculados)} deles estão vinculados: o DaVinci para de mandar estoque para eles.`}</p>`:'';
 const fora=recusados.length?anuLixRecusas(recusados,`${recusados.length===1?'Este não pode ser excluído e continua marcado':'Estes não podem ser excluídos e continuam marcados'}:`):'';
 return `<p data-lst-lix-pergunta>Excluir ${plural(n,'anúncio','anúncios')}? Saem só do DaVinci; o anúncio na loja não muda.</p>${vinc}${fora}<p class="p2-lix-nota">Eles vão para a lixeira e podem ser restaurados. Enquanto estiverem lá, nenhuma leitura da loja os traz de volta.</p><p class="p2-dialog-error" role="alert" hidden></p>${lixBotoes(ANU_LIX_CANCELAR,'<button type="button" data-lst-lix-excluir>Excluir</button>')}`;
}
async function anuExcluirAbrir(){
 if(!anuPodeExcluir()||!anuMarcados.size)return;
 const ids=[...anuMarcados.keys()];
 if(ids.length>ANU_LIX_MAX){message(`Marque até ${qty(ANU_LIX_MAX)} anúncios por vez (${qty(ids.length)} marcados). Nada foi excluído.`,true);return;}
 const dialog=openProductDialog('anuncio-delete-dialog','Excluir selecionados','<button type="button" class="secondary p2-lix-fechar" data-dialog-close>Fechar</button><div class="p2-lix" data-lst-lix-corpo></div>');
 const atual=anuLix={dialog,ids,pode:[],vinculados:0,recusados:[],detalhes:{}};
 anuLixMostra('<p class="p2-lix-nota" role="status">Conferindo…</p>',true);
 let d;
 try{d=await davinciPost(ANU_LIX_ROTAS.excluir,{ids,so_conferir:true});}
 catch(e){if(anuLix===atual)anuLixMostra(`<p class="p2-lix-nota" role="status">${esc(e?.message||'O DaVinci não respondeu agora.')}</p>${lixBotoes('<button type="button" data-lst-lix-de-novo>Tentar de novo</button>')}`);return;}
 if(anuLix!==atual)return;
 const detalhes=d?.detalhes&&typeof d.detalhes==='object'?d.detalhes:{};
 Object.assign(atual,{detalhes,pode:ids.filter(id=>id in detalhes),vinculados:ids.filter(id=>detalhes[id]==='vinculado').length,recusados:Array.isArray(d?.recusados)?d.recusados:[]});
 anuLixMostra(anuLixPergunta());
}
async function anuLixExcluir(){
 const atual=anuLix;if(!atual?.pode.length||atual.dialog.dataset.busy==='1')return;
 const dialog=atual.dialog;dialog.dataset.busy='1';dialog.querySelectorAll('.form-footer button').forEach(b=>{b.disabled=true;});
 let d;
 try{d=await davinciPost(ANU_LIX_ROTAS.excluir,{ids:atual.pode,confirmados:atual.pode,vistos:atual.detalhes});}
 catch(e){
  if(anuLix!==atual||!dialog.isConnected)return;
  dialog.dataset.busy='0';dialog.querySelectorAll('.form-footer button').forEach(b=>{b.disabled=false;});
  const p=dialog.querySelector('.p2-dialog-error');if(p){p.textContent=e?.message||'Sem resposta agora. Abra a lista de novo para conferir o que saiu.';p.hidden=false;}
  return;
 }
 const saiu=Array.isArray(d?.excluidos)?d.excluidos.map(String):[],recusados=[...atual.recusados,...(Array.isArray(d?.recusados)?d.recusados:[])];
 const at=Date.now(),copia=anuData?.copia?.captured_at||null;
 for(const id of saiu){anuSairam.set(id,{at,copia});anuMarcados.delete(id);anuNaoSaiu.delete(id);}
 for(const x of recusados)if(anuMarcados.has(String(x.id)))anuNaoSaiu.set(String(x.id),String(x.motivo||'não saiu'));
 const linhas=[saiu.length?`${plural(saiu.length,'anúncio saiu','anúncios saíram')} do DaVinci e ${saiu.length===1?'foi':'foram'} para a lixeira. A loja não mudou.`:'Nenhum anúncio saiu.'];
 const html=`<p class="p2-lix-resultado" role="status" data-lst-lix-resultado>${esc(linhas[0])}</p>${anuLixRecusas(recusados,`${recusados.length===1?'Este não saiu e continua marcado':'Estes não saíram e continuam marcados'}:`)}${lixBotoes('<button type="button" data-dialog-close>Fechar</button>')}`;
 if(anuLix===atual&&!anuLixMostra(html))message(linhas[0]);
 if(anuOnTab())anuRender();
 if(saiu.length)anuLixReler();
}
// A cópia do DaVinci relida agora (só lê o DaVinci): com ela, a lista volta a vir do ERP já sem os que saíram.
async function anuLixReler(){
 try{await fetch(anuRota('releitura'),{method:'POST',headers:{'Content-Type':'application/json','X-ERP-Local':'1'},body:'{}'});}catch(_){}
 anuKey=null;if(anuOnTab())anuRender();
}
// A lixeira: os excluídos (do mais novo), com a caixinha de cada um e "Restaurar" (volta como estava).
async function anuLixeiraAbrir(){
 if(!anuPodeExcluir())return;
 const dialog=openProductDialog('anuncio-lixeira-dialog','Lixeira dos anúncios','<button type="button" class="secondary p2-lix-fechar" data-dialog-close>Fechar</button><div class="p2-lix" data-lst-lix-corpo></div>');
 const atual=anuLix={dialog,lixeira:true,itens:[],marcados:new Set()};
 anuLixMostra('<p class="p2-lix-nota" role="status">Lendo a lixeira…</p>',true);
 let d=null,erro='';
 try{const r=await fetch(ANU_LIX_ROTAS.lixeira,{credentials:'same-origin',headers:{Accept:'application/json'}});d=await r.json().catch(()=>null);if(!r.ok)erro=davinciErrorText(d,r.status,false);}
 catch(_){erro='O DaVinci não respondeu agora.';}
 if(anuLix!==atual)return;
 if(erro||!Array.isArray(d?.itens)){anuLixMostra(`<p class="p2-lix-nota" role="status">${esc(erro||'Não deu para ler a lixeira agora.')}</p>${lixBotoes('<button type="button" data-lst-lixeira-de-novo>Tentar de novo</button>')}`);return;}
 atual.itens=d.itens;atual.total=Number(d.total||d.itens.length);anuLixeiraPinta();
}
function anuLixeiraPinta(){
 const atual=anuLix;if(!atual?.lixeira)return;
 if(!atual.itens.length){anuLixMostra(`<p data-lst-lixeira-vazia>A lixeira está vazia.</p>${lixBotoes('<button type="button" data-dialog-close>Fechar</button>')}`);return;}
 const quando=v=>{const t=Date.parse(v||'');return t?new Date(t).toLocaleString('pt-BR',{dateStyle:'short',timeStyle:'short'}):'—';};
 const linhas=atual.itens.map(x=>[`<input type="checkbox" data-lst-lixeira-item="${esc(x.id)}" ${atual.marcados.has(x.id)?'checked':''} aria-label="Marcar ${esc(x.anuncio)}">`,lixVazio(anuPlataformaNome(x.plataforma)),lixVazio(x.conta),lixVazio(x.anuncio),lixVazio(x.variacao),lixVazio(x.sku),esc(quando(x.excluido_em)),lixVazio(x.excluido_por)]);
 const mais=atual.total>atual.itens.length?`<p class="p2-lix-nota">Mostrando os ${qty(atual.itens.length)} mais novos de ${qty(atual.total)}.</p>`:'';
 const n=atual.marcados.size;
 anuLixMostra(`<p>${plural(atual.total,'anúncio na lixeira','anúncios na lixeira')}. Restaurar devolve o anúncio ao DaVinci como estava.</p>${lixTabela([[''],['Plataforma'],['Conta'],['Anúncio'],['Variação'],['SKU'],['Excluído em'],['Por']],linhas)}${mais}<p class="p2-dialog-error" role="alert" hidden></p>${lixBotoes('<button type="button" class="secondary" data-dialog-close>Fechar</button>',`<button type="button" data-lst-lixeira-restaurar ${n?'':'disabled'}>Restaurar${n?` (${qty(n)})`:''}</button>`)}`);
}
async function anuLixeiraRestaurar(){
 const atual=anuLix;if(!atual?.lixeira||!atual.marcados.size||atual.dialog.dataset.busy==='1')return;
 const dialog=atual.dialog,ids=[...atual.marcados];dialog.dataset.busy='1';dialog.querySelectorAll('.form-footer button').forEach(b=>{b.disabled=true;});
 let d;
 try{d=await davinciPost(ANU_LIX_ROTAS.restaurar,{ids});}
 catch(e){
  if(anuLix!==atual||!dialog.isConnected)return;
  dialog.dataset.busy='0';dialog.querySelectorAll('.form-footer button').forEach(b=>{b.disabled=false;});
  const p=dialog.querySelector('.p2-dialog-error');if(p){p.textContent=e?.message||'Sem resposta agora. Abra a lixeira de novo para conferir.';p.hidden=false;}
  return;
 }
 const voltou=new Set((Array.isArray(d?.restaurados)?d.restaurados:[]).map(String)),recusados=Array.isArray(d?.recusados)?d.recusados:[];
 for(const x of atual.itens)if(voltou.has(String(x.id))&&x.chave_id)anuSairam.delete(x.chave_id);
 atual.itens=atual.itens.filter(x=>!voltou.has(String(x.id)));atual.total=Math.max(0,atual.total-voltou.size);atual.marcados=new Set([...atual.marcados].filter(id=>!voltou.has(id)));
 const texto=`${voltou.size?`${plural(voltou.size,'anúncio voltou','anúncios voltaram')} ao DaVinci.`:'Nenhum anúncio voltou.'}${recusados.length?` ${plural(recusados.length,'não voltou','não voltaram')}: ${recusados.map(x=>`${x.nome||x.id} (${x.motivo})`).join('; ')}.`:''}`;
 if(anuLix===atual){anuLixeiraPinta();const p=dialog.querySelector('[data-lst-lix-corpo]');p?.insertAdjacentHTML('afterbegin',`<p class="p2-lix-resultado" role="status" data-lst-lixeira-resultado>${esc(texto)}</p>`);}
 else message(texto);
 if(voltou.size)anuLixReler();
}
// Os botões das duas janelas (o Cancelar e o Fechar são o [data-dialog-close] de sempre, em product-list.js).
document.addEventListener('click',e=>{
 if(!anuLix?.dialog?.isConnected||!e.target.closest?.('#anuncio-delete-dialog,#anuncio-lixeira-dialog'))return;
 if(e.target.closest('[data-lst-lix-de-novo]')){anuExcluirAbrir();return;}
 if(e.target.closest('[data-lst-lixeira-de-novo]')){anuLixeiraAbrir();return;}
 if(e.target.closest('[data-lst-lix-excluir]')){anuLixExcluir();return;}
 const restaurar=e.target.closest('[data-lst-lixeira-restaurar]');if(restaurar){if(!restaurar.disabled)anuLixeiraRestaurar();return;}
});
document.addEventListener('change',e=>{
 const item=e.target.closest?.('[data-lst-lixeira-item]');
 if(!item||!anuLix?.lixeira||!e.target.closest('#anuncio-lixeira-dialog'))return;
 if(item.checked)anuLix.marcados.add(item.dataset.lstLixeiraItem);else anuLix.marcados.delete(item.dataset.lstLixeiraItem);
 const b=anuLix.dialog.querySelector('[data-lst-lixeira-restaurar]'),n=anuLix.marcados.size;
 if(b){b.disabled=!n;b.textContent=n?`Restaurar (${qty(n)})`:'Restaurar';}
});

// M-162 item 10: o Excel leva a lista inteira como está (todas=1 com a busca e os filtros), nas colunas
// do Layout, com as mudanças feitas agora na tela (a sobreposição); estoques como número. M-710: Estoque Flex
// como número e Flex como texto; o Estoque produto do código sem registro no Estoque, "Sem registro no Estoque".
function anuExcelValue(key,r){
 const linked=r.situacao==='Vinculado';
 if(key==='plataforma')return anuPlataformaNome(r.plataforma,r.plataforma_nome);
 if(key==='equipe')return equipeDoCadastro(r.equipe);
 if(key==='nome_produto')return linked?r.produto_nome||'':'';
 if(key==='sku_produto')return linked?r.produto_numero||r.produto_sku||'':'';
 if(key==='estoque_produto'&&r.sem_registro_estoque===true)return 'Sem registro no Estoque';
 if(key==='estoque_anuncio'||key==='estoque_produto'||key==='estoque_flex')return anuNum(r[key]);
 return r[key]===null||r[key]===undefined?'':String(r[key]);
}
async function anuExcel(){
 if(anuExcelBusy)return;
 const cols=anuVisibleColumns();
 if(!cols.length){message('Marque ao menos uma coluna no Layout.',true);return;}
 if(anuNothing()){message('Nenhum anúncio nesta seleção.',true);return;}
 anuExcelBusy=true;anuRender();
 try{
  const p=anuParams();p.set('todas','1');
  const r=await fetch(anuRota('lista')+'?'+p,{headers:{Accept:'application/json'}}),d=await r.json().catch(()=>null);
  if(!r.ok||!d||!Array.isArray(d.rows))throw new Error(d?.message||'Não foi possível montar a planilha.');
  const rows=d.rows.map(anuWithOverlay);
  if(!rows.length){message('Nenhum anúncio nesta seleção.',true);return;}
  // Com a Situação na planilha e algum "Nada a vincular" nela, o Motivo vai no fim.
  const sheet=cols.some(c=>c.key==='situacao')&&rows.some(r=>r.motivo)?[...cols,{key:'motivo',label:'Motivo',width:240}]:cols;
  xlsxDownload(`anuncios-${localDay()}.xlsx`,xlsxWorkbook('Anúncios',sheet.map(c=>c.label),rows.map(row=>sheet.map(c=>anuExcelValue(c.key,row))),{widths:sheet.map(c=>Math.max(8,Math.round(c.width/7)))}));
  message(`Planilha com ${plural(rows.length,'anúncio','anúncios')} baixada.`);
 }catch(e){message(e?.message||'Não foi possível montar a planilha.',true);}
 finally{anuExcelBusy=false;if(anuOnTab())anuRender();}
}

// ─── Atualizar (M-162 item 4; contrato §5) ───────────────────────────────────────────────────────
// Funções públicas (a aba Produto x Anúncio usa as mesmas, com as contas visíveis dela):
//  • atualizarBotao(escopo, visiveis) → HTML do botão azul "Atualizar ▾" e, aberto, do menu "O que
//    atualizar". Vai dentro do form .catalog-bar da aba. `escopo` = nome curto da aba ('anuncios',
//    'produto_anuncio'); `visiveis` = as contas que os filtros da aba deixam à vista, no formato do
//    contas_visiveis do ERP: [{integration_id, conta, plataforma, plataforma_nome, equipe}].
//    "Geral · todas as visíveis (N contas)" = as visíveis que também vieram em
//    GET /api/anuncios/atualizar-contas/contas (as que a pessoa pode marcar); "Por conta" = as
//    marcadas entre elas ("conta · plataforma", A–Z, nenhuma marcada).
//  • atualizarFaixa(escopo) → HTML da faixa de andamento (sempre um elemento; escondido sem tarefa).
//    A faixa e o rótulo do botão mudam sozinhos (sem redesenhar a tela) a cada leitura do job.
//  • atualizarAoTerminar(escopo, fn) → fn() roda quando a cópia nova chegou (ou passou o prazo de
//    5 min): é ali que a aba relê a lista. Roda para todas as abas registradas (a tarefa é uma só).
//  • atualizarEstado (só leitura) → {fase: '' | 'tarefa' | 'copia', job_id, job, escopo}.
//  • atualizarTempos → {tarefa, copia, copiaMax} em ms (os testes encurtam).
// O caminho: POST /api/anuncios/atualizar-contas {integration_ids, modo} → 201 {job_id} (409 com
// detail.message: mostrado no menu); GET /api/jobs/{id} até status terminal (barra processed/total,
// result.em_leitura); POST /api/erp-local/anuncios/releitura; GET /api/erp-local/reference até o
// snapshot.captured_at passar do finished_at do job ("Lendo a cópia do DaVinci…"); então fn().
// Os cliques (data-atualizar-…) são tratados aqui; anunciosAfterRender ajusta o menu na janela.
// M-815 (Harry 12/12/2026), SÓ na aba Anúncios (ATUALIZAR_NOVO; a Produto x Anúncio fica com o menu de
// antes até o Eduardo decidir): o menu tem 330px e as opções, nesta ordem, "Um anúncio" (marcada; o
// campo do número → POST /api/anuncios/atualizar-um, na hora, mesmo com outra leitura em andamento),
// "Anúncios novos · todas as contas" (modo novos), "Por conta" (cada conta com a hora da última leitura:
// "lida hoje 10:25", "lida 11/12 10:04" ou "nunca lida"), "Geral" e "Só vincular · sem ler a loja" (modo
// so_vincular, só nas contas que guardam os anúncios lidos), com a dica de cada uma embaixo. O aviso do
// fim: "N lidos · N novos · N vinculados · N continuam sem vínculo" e as contas com erro e o motivo.
// M-814 item 2: ao abrir a aba, POST /api/anuncios/vincular-ao-abrir em silêncio (o servidor decide:
// chave desligada, quem só vê, há menos de 10 min ou outra rodada = nada); começou e criou vínculo = a
// lista relê sozinha quando a cópia nova chegar.
const atualizarTempos={tarefa:2000,copia:3000,copiaMax:5*60*1000};
const ATUALIZAR_KEY='erp.produtos2.atualizar',atualizarVisiveis={},atualizarOuvintes={};
let atualizarAberto='',atualizarMenu=null,atualizarSeq=0,atualizarRetomado=false;
let atualizarEstado={fase:'',job_id:null,job:null,escopo:''};
function atualizarAoTerminar(escopo,fn){atualizarOuvintes[escopo]=fn;}
function atualizarElegiveis(escopo){
 const pode=new Map((atualizarMenu?.contas?.contas||[]).map(c=>[String(c.integration_id),c])),out=new Map();
 for(const v of atualizarVisiveis[escopo]||[]){
  const id=String(v?.integration_id??''),c=pode.get(id);if(!c||out.has(id))continue;
  out.set(id,{id,rotulo:`${String(v.conta??c.conta??'').trim()} · ${anuPlataformaNome(v.plataforma??c.plataforma,v.plataforma_nome,c.plataforma_nome)}`,lida:c.ultima_lida||null});
 }
 return [...out.values()].sort((a,b)=>a.rotulo.localeCompare(b.rotulo,'pt-BR'));
}
const atualizarRotulo=()=>atualizarEstado.fase?'Atualizando…':'Atualizar';
function atualizarBotao(escopo,visiveis){
 atualizarVisiveis[escopo]=Array.isArray(visiveis)?visiveis:[];
 atualizarRetomar();
 const open=atualizarAberto===escopo;
 return `<div class="catalog-bar-filter" data-atualizar-wrap="${esc(escopo)}"><button type="button" class="catalog-bar-button catalog-bar-primary" data-atualizar-menu="${esc(escopo)}" aria-haspopup="true" aria-expanded="${open}" title="Ler os anúncios das contas e vincular pelo SKU">${catalogBarIcons.refresh}<span data-atualizar-rotulo>${atualizarRotulo()}</span>${catalogBarIcons.down}</button>${open?atualizarMenuHtml(escopo):''}</div>`;
}
const ATUALIZAR_NOVO=new Set(['anuncios']);
const atualizarNovo=escopo=>ATUALIZAR_NOVO.has(escopo);
const ATUALIZAR_DICAS={um:'Lê só esse anúncio e já vincula, em segundos. Roda mesmo com outra leitura em andamento.',novos:'Lê só o que foi criado ou mudou na loja desde a última leitura de cada conta, e já vincula.',por_conta:'Lê tudo das contas marcadas e já vincula. Pode levar alguns minutos por conta.',geral:'Lê tudo de todas as contas e já vincula.',so_vincular:'Vincula pelo código os anúncios já lidos que estão sem vínculo. Não lê a loja; leva segundos.'};
const ATUALIZAR_NUMERO='Número do anúncio (MLB, ASIN ou ID)';
// "lida hoje 10:25" / "lida 11/12 10:04" / "nunca lida" (hora deste computador).
function atualizarLidaTexto(lida){
 const t=Date.parse(lida?.terminou_em||lida?.iniciou_em||'');
 if(!Number.isFinite(t))return {texto:'nunca lida',nunca:true};
 const d=new Date(t),hoje=new Date(),dd=n=>String(n).padStart(2,'0'),hora=`${dd(d.getHours())}:${dd(d.getMinutes())}`;
 const mesmoDia=d.getFullYear()===hoje.getFullYear()&&d.getMonth()===hoje.getMonth()&&d.getDate()===hoje.getDate();
 return {texto:mesmoDia?`lida hoje ${hora}`:`lida ${dd(d.getDate())}/${dd(d.getMonth()+1)} ${hora}`,nunca:false};
}
// As contas de cada opção que lê ou vincula em todas: "Anúncios novos" = todas as que a pessoa pode
// atualizar e têm leitor; "Só vincular" = as que guardam os anúncios lidos (ML, Shopee, Amazon).
function atualizarContasDoModo(escopo,modo){
 const todas=(atualizarMenu?.contas?.contas||[]).map(c=>({...c,id:String(c.integration_id)}));
 if(modo==='novos')return todas.filter(c=>c.tem_leitor);
 if(modo==='so_vincular')return todas.filter(c=>c.guarda_variacoes);
 const eleg=atualizarElegiveis(escopo);
 return modo==='por_conta'?eleg.filter(c=>atualizarMenu?.marcadas?.has(c.id)):eleg;
}
function atualizarMenuNovoHtml(escopo){
 const m=atualizarMenu||{},d=m.contas,eleg=atualizarElegiveis(escopo),marcadas=eleg.filter(c=>m.marcadas?.has(c.id)),name=`atualizar-modo-${esc(escopo)}`;
 const n=m.carregando?'…':qty(eleg.length);
 const radio=(v,t)=>`<label class="catalog-bar-line"><input type="radio" name="${name}" value="${v}" data-atualizar-modo="${esc(escopo)}" ${m.modo===v?'checked':''}>${t}</label>`;
 const numero=m.modo==='um'?`<label class="lst-menu-search lst-atualizar-numero"><input type="text" data-atualizar-numero="${esc(escopo)}" data-lst-focus="atualizar-numero" value="${esc(m.numero||'')}" maxlength="80" placeholder="${ATUALIZAR_NUMERO}" aria-label="${ATUALIZAR_NUMERO}" autocomplete="off" spellcheck="false"></label>`:'';
 const lista=m.modo==='por_conta'?`<div class="catalog-bar-options lst-atualizar-contas">${eleg.map(c=>{const l=atualizarLidaTexto(c.lida);return `<label><input type="checkbox" data-atualizar-conta="${esc(c.id)}" ${m.marcadas.has(c.id)?'checked':''}><span class="lst-atualizar-conta">${esc(c.rotulo)}</span><span class="lst-atualizar-lida${l.nunca?' is-nunca':''}" data-atualizar-lida="${esc(c.id)}">${esc(l.texto)}</span></label>`;}).join('')||'<p class="catalog-bar-note">Nenhuma conta visível para atualizar.</p>'}</div>`:'';
 const notas=[];
 if(m.carregando)notas.push(['nota','Carregando as contas…']);
 if(m.erro)notas.push(['erro',m.erro]);
 if(d&&!d.pode_atualizar)notas.push(['erro','Você pode ver, mas não atualizar: falta a permissão de editar Produtos.']);
 // "Um anúncio" roda mesmo com outra leitura em andamento; as outras esperam a rodada acabar.
 if(m.modo!=='um'){
  if(atualizarEstado.fase)notas.push(['nota','Já tem uma atualização sua em andamento (a faixa acima mostra).']);
  else if(d?.em_andamento)notas.push(['erro',d.em_andamento.message||'Já tem outra rodada em andamento. Tente quando terminar.']);
 }
 const alvo=m.modo==='um'?String(m.numero||'').trim():atualizarContasDoModo(escopo,m.modo).length;
 const livre=m.modo==='um'||(!atualizarEstado.fase&&!d?.em_andamento);
 const pode=!m.carregando&&!m.enviando&&!!d&&!!d.pode_atualizar&&livre&&!!alvo;
 return `<div class="catalog-bar-menu lst-menu lst-menu-right lst-atualizar lst-atualizar-novo" data-atualizar-box="${esc(escopo)}" role="group" aria-label="O que atualizar"><div class="catalog-bar-menu-title">O que atualizar</div><p class="catalog-bar-note">Lê os anúncios na loja. No fim de toda leitura, vincula sozinho pelo código.</p><div role="radiogroup" aria-label="O que atualizar">${radio('um','Um anúncio')}${numero}${radio('novos','Anúncios novos · todas as contas')}${radio('por_conta',`Por conta · ${qty(marcadas.length)} ${marcadas.length===1?'marcada':'marcadas'}`)}${lista}${radio('geral',`Geral · todas as visíveis (${n} ${eleg.length===1?'conta':'contas'})`)}${radio('so_vincular','Só vincular · sem ler a loja')}</div><p class="catalog-bar-note" data-atualizar-dica>${esc(ATUALIZAR_DICAS[m.modo]||'')}</p>${notas.map(([k,t])=>`<p class="${k==='erro'?'lst-erro':'catalog-bar-note'}"${k==='erro'?' role="alert"':''}>${esc(t)}</p>`).join('')}<div class="catalog-bar-menu-foot"><span></span><button type="button" class="catalog-bar-button catalog-bar-primary" data-atualizar-go="${esc(escopo)}" ${pode?'':'disabled'}>${m.enviando?(m.modo==='um'?'Lendo…':'Enviando…'):'Atualizar'}</button></div></div>`;
}
function atualizarMenuHtml(escopo){
 if(atualizarNovo(escopo))return atualizarMenuNovoHtml(escopo);
 const m=atualizarMenu||{},d=m.contas,eleg=atualizarElegiveis(escopo),marcadas=eleg.filter(c=>m.marcadas?.has(c.id)),name=`atualizar-modo-${esc(escopo)}`;
 const n=m.carregando?'…':qty(eleg.length);
 const radio=(v,t)=>`<label class="catalog-bar-line"><input type="radio" name="${name}" value="${v}" data-atualizar-modo="${esc(escopo)}" ${m.modo===v?'checked':''}>${t}</label>`;
 const lista=m.modo==='por_conta'?`<div class="catalog-bar-options lst-atualizar-contas">${eleg.map(c=>`<label><input type="checkbox" data-atualizar-conta="${esc(c.id)}" ${m.marcadas.has(c.id)?'checked':''}>${esc(c.rotulo)}</label>`).join('')||'<p class="catalog-bar-note">Nenhuma conta visível para atualizar.</p>'}</div>`:'';
 const notas=[];
 if(m.carregando)notas.push(['nota','Carregando as contas…']);
 if(m.erro)notas.push(['erro',m.erro]);
 if(d&&!d.pode_atualizar)notas.push(['erro','Você pode ver, mas não atualizar: falta a permissão de editar Produtos.']);
 if(atualizarEstado.fase)notas.push(['nota','Já tem uma atualização sua em andamento (a faixa acima mostra).']);
 else if(d?.em_andamento)notas.push(['erro',d.em_andamento.message||'Já tem outra rodada em andamento. Tente quando terminar.']);
 const pode=!m.carregando&&!m.enviando&&!!d&&!!d.pode_atualizar&&!atualizarEstado.fase&&!d.em_andamento&&(m.modo==='geral'?eleg.length>0:marcadas.length>0);
 return `<div class="catalog-bar-menu lst-menu lst-menu-right lst-atualizar" data-atualizar-box="${esc(escopo)}" role="group" aria-label="O que atualizar"><div class="catalog-bar-menu-title">O que atualizar</div><p class="catalog-bar-note">Ler os anúncios das contas e vincular pelo SKU.</p><div role="radiogroup" aria-label="O que atualizar">${radio('geral',`Geral · todas as visíveis (${n} ${eleg.length===1?'conta':'contas'})`)}${radio('por_conta',`Por conta · ${qty(marcadas.length)} ${marcadas.length===1?'marcada':'marcadas'}`)}</div>${lista}<p class="catalog-bar-note">Pode levar alguns minutos por conta; roda uma leitura por vez.</p>${notas.map(([k,t])=>`<p class="${k==='erro'?'lst-erro':'catalog-bar-note'}"${k==='erro'?' role="alert"':''}>${esc(t)}</p>`).join('')}<div class="catalog-bar-menu-foot"><span></span><button type="button" class="catalog-bar-button catalog-bar-primary" data-atualizar-go="${esc(escopo)}" ${pode?'':'disabled'}>${m.enviando?'Enviando…':'Atualizar'}</button></div></div>`;
}
async function atualizarAbrir(escopo){
 const seq=++atualizarSeq;
 atualizarAberto=escopo;atualizarMenu={seq,modo:atualizarNovo(escopo)?'um':'geral',numero:'',marcadas:new Set(),contas:null,carregando:true,erro:'',enviando:false};
 anuRender();
 let d=null,erro='';
 try{
  const r=await fetch('/api/anuncios/atualizar-contas/contas',{credentials:'same-origin',headers:{Accept:'application/json'}});
  d=await r.json().catch(()=>null);
  if(!r.ok||!d||!Array.isArray(d.contas)){erro=davinciErrorText(d,r.status,false);d=null;}
 }catch(_){erro='Sem resposta do DaVinci. Tente de novo.';}
 if(atualizarMenu?.seq!==seq)return;
 Object.assign(atualizarMenu,{contas:d,erro,carregando:false});
 if(atualizarAberto===escopo){anuRender();if(atualizarMenu.modo==='um'&&!document.activeElement?.matches?.('input,textarea'))anuRefocus(`[data-atualizar-numero="${anuSel(escopo)}"]`);}
}
// Fecha sem redesenhar: o mesmo clique ainda segue para o que foi clicado fora do menu.
function atualizarFechar(){
 if(!atualizarAberto)return;
 atualizarAberto='';atualizarMenu=null;atualizarSeq++;
 document.querySelector('[data-atualizar-box]')?.remove();
 document.querySelectorAll('[data-atualizar-menu]').forEach(b=>b.setAttribute('aria-expanded','false'));
}
async function atualizarIr(escopo){
 const m=atualizarMenu;if(!m||m.enviando)return;
 // Sem a permissão de editar Produtos, nada sai daqui (nem pelo Enter no número): o botão já vem apagado.
 if(!m.contas?.pode_atualizar||m.carregando)return;
 if(atualizarNovo(escopo)&&m.modo==='um'){atualizarUm(escopo);return;}
 if(atualizarEstado.fase)return;
 const ids=(atualizarNovo(escopo)?atualizarContasDoModo(escopo,m.modo):m.modo==='geral'?atualizarElegiveis(escopo):atualizarElegiveis(escopo).filter(c=>m.marcadas.has(c.id))).map(c=>c.id);
 if(!ids.length){m.erro='Marque ao menos uma conta para atualizar.';anuRender();return;}
 m.enviando=true;m.erro='';anuRender();
 try{
  const r=await davinciPost('/api/anuncios/atualizar-contas',{integration_ids:ids,modo:m.modo});
  const ign=Array.isArray(r.ignoradas)?r.ignoradas.length:Number(r.ignoradas||0),contas=Number(r.contas??ids.length-ign);
  if(atualizarMenu===m)atualizarFechar();
  message(`Atualizar começou: ${plural(contas,'conta','contas')}${ign?` (${plural(ign,'ignorada','ignoradas')}: arquivada, do Bling ou fora da sua equipe)`:''}. A lista relê sozinha no fim.`);
  atualizarSeguir(String(r.job_id),escopo);
 }catch(e){if(atualizarMenu===m){m.enviando=false;m.erro=e?.message||'O DaVinci não aceitou agora. Tente de novo.';}}
 anuRender();
}
// "Um anúncio": a resposta vem na hora (o vínculo já foi gravado). Não achou = o aviso fica no menu
// (dá para corrigir o número); achou = o menu fecha, o aviso diz o que mudou e a lista relê sozinha
// quando a cópia do DaVinci passar da hora da leitura.
function atualizarUmTexto(r){
 const contas=(Array.isArray(r.contas)?r.contas:[]).map(c=>`${String(c.conta??'').trim()} · ${anuPlataformaNome(c.plataforma)}`);
 const partes=[plural(Number(r.lidos||0),'lido','lidos'),plural(Number(r.vinculados||0),'vinculado','vinculados')];
 if(Number(r.ja_vinculados))partes.push(`${qty(Number(r.ja_vinculados))} já ${Number(r.ja_vinculados)===1?'vinculado':'vinculados'}`);
 const sem=Number(r.sem_vinculo||0);partes.push(`${qty(sem)} ${sem===1?'continua':'continuam'} sem vínculo`);
 let t=`Anúncio ${r.numero}${contas.length?` (${contas.join(', ')})`:''}: ${partes.join(' · ')}.`;
 const erros=Array.isArray(r.erros)?r.erros:[];
 if(erros.length)t+=` ${erros.length===1?'Conta com erro':'Contas com erro'}: ${erros.map(e=>`${String(e.conta??'').trim()} (${String(e.motivo??'erro').replace(/\.$/,'')})`).join('; ')}.`;
 return t;
}
async function atualizarUm(escopo){
 const m=atualizarMenu,numero=String(m?.numero||'').trim();if(!m||m.enviando)return;
 if(!numero){m.erro='Digite o número do anúncio (MLB, ASIN ou ID).';anuRender();anuRefocus(`[data-atualizar-numero="${anuSel(escopo)}"]`);return;}
 m.enviando=true;m.erro='';anuRender();
 try{
  const r=await davinciPost('/api/anuncios/atualizar-um',{numero});
  if(!r.encontrado){
   if(atualizarMenu===m){m.enviando=false;m.erro=r.message||'Anúncio não encontrado em nenhuma conta.';anuRender();anuRefocus(`[data-atualizar-numero="${anuSel(escopo)}"]`);}
   else message(`Anúncio ${numero}: ${r.message||'Anúncio não encontrado em nenhuma conta.'}`,true); // o menu já foi fechado
   return;
  }
  if(atualizarMenu===m)atualizarFechar();
  message(`${atualizarUmTexto(r)} A lista relê sozinha em instantes.`,!!(r.erros||[]).length);
  if(Number(r.lidos))atualizarRelerCopia(Date.parse(r.lido_em||'')||Date.now());
 }catch(e){if(atualizarMenu===m){m.enviando=false;m.erro=e?.message||'O DaVinci não aceitou agora. Tente de novo.';}}
 anuRender();
}
// Relê a lista quando a cópia do DaVinci passar de `fim` (ms): o "Um anúncio" e o vínculo de quando a
// aba abre. Só lê (releitura do ERP e a hora da cópia), sem faixa nem aviso; uma espera por vez.
let atualizarRelerSeq=0;
async function atualizarRelerCopia(fim){
 const seq=++atualizarRelerSeq,desde=Date.now();
 const pronto=captured=>captured&&Date.parse(captured)>fim;
 const terminar=()=>{if(seq===atualizarRelerSeq)for(const fn of Object.values(atualizarOuvintes))try{fn();}catch(_){}};
 let captured=null;
 try{const r=await fetch(anuRota('releitura'),{method:'POST',headers:{'Content-Type':'application/json','X-ERP-Local':'1'},body:'{}'});const d=await r.json().catch(()=>null);if(r.ok&&d)captured=d.captured_at||null;}catch(_){}
 while(seq===atualizarRelerSeq&&!pronto(captured)&&Date.now()-desde<atualizarTempos.copiaMax){
  await new Promise(ok=>setTimeout(ok,atualizarTempos.copia));
  if(seq!==atualizarRelerSeq)return;
  try{const r=await fetch(anuRota('copia'),{headers:{Accept:'application/json'}});const info=r.ok?await r.json().catch(()=>null):null;captured=info?.snapshot?.captured_at||captured;if(info&&state&&typeof info==='object'){state.reference=info;if(typeof updateReferenceAge==='function')updateReferenceAge();}}catch(_){}
 }
 terminar();
}
// M-814 item 2: uma vez por abertura da tela. Quem decide é o servidor; aqui só segue a tarefa em
// silêncio e relê a lista se ela criou vínculo.
let anuAoAbrirFeito=false;
async function anuVincularAoAbrir(){
 if(anuAoAbrirFeito)return;anuAoAbrirFeito=true;
 let r=null;try{r=await davinciPost('/api/anuncios/vincular-ao-abrir',{});}catch(_){return;}
 if(!r?.iniciado||!r.job_id)return;
 const id=String(r.job_id),desde=Date.now();
 while(Date.now()-desde<atualizarTempos.copiaMax){
  await new Promise(ok=>setTimeout(ok,atualizarTempos.tarefa));
  let job=null;try{const x=await fetch(`/api/jobs/${encodeURIComponent(id)}`,{credentials:'same-origin',headers:{Accept:'application/json'}});job=x.ok?await x.json().catch(()=>null):null;}catch(_){}
  if(!job||!ATUALIZAR_FIM.includes(String(job.status)))continue;
  if(Number(job.result?.vinculos_criados))atualizarRelerCopia(Date.parse(job.finished_at||'')||Date.now());
  return;
 }
}
// A tarefa continua no DaVinci se a tela recarregar: o id fica nesta aba do navegador para seguir.
function atualizarRetomar(){
 if(atualizarRetomado)return;atualizarRetomado=true;
 if(atualizarEstado.fase)return;
 let saved=null;try{saved=JSON.parse(sessionStorage.getItem(ATUALIZAR_KEY)||'null');}catch(_){}
 if(saved&&saved.job_id)atualizarSeguir(String(saved.job_id),String(saved.escopo||''));
}
function atualizarSeguir(jobId,escopo){
 atualizarEstado={fase:'tarefa',job_id:jobId,job:null,escopo,falhas:0};
 try{sessionStorage.setItem(ATUALIZAR_KEY,JSON.stringify({job_id:jobId,escopo}));}catch(_){}
 atualizarDesenhar();atualizarPasso(atualizarEstado);
}
const ATUALIZAR_FIM=['succeeded','failed','cancelled'];
async function atualizarPasso(s){
 if(atualizarEstado!==s||s.fase!=='tarefa')return;
 let job=null,status=0;
 try{const r=await fetch(`/api/jobs/${encodeURIComponent(s.job_id)}`,{credentials:'same-origin',headers:{Accept:'application/json'}});status=r.status;job=r.ok?await r.json().catch(()=>null):null;}catch(_){}
 if(atualizarEstado!==s)return;
 if(!job||typeof job!=='object'){
  if(status===404||++s.falhas>=5){atualizarFim(s,{erro:'Não deu para acompanhar a atualização agora; ela continua no DaVinci.'});return;}
  setTimeout(()=>atualizarPasso(s),atualizarTempos.tarefa);return;
 }
 s.falhas=0;s.job=job;atualizarDesenhar();
 if(ATUALIZAR_FIM.includes(String(job.status))){atualizarCopia(s);return;}
 setTimeout(()=>atualizarPasso(s),atualizarTempos.tarefa);
}
// Terminou: pede a releitura ao ERP (só lê o DaVinci) e espera a cópia passar da hora do fim.
async function atualizarCopia(s){
 s.fase='copia';s.desde=Date.now();s.fim=Date.parse(s.job?.finished_at||'')||Date.now();atualizarDesenhar();
 let captured=null;
 try{const r=await fetch(anuRota('releitura'),{method:'POST',headers:{'Content-Type':'application/json','X-ERP-Local':'1'},body:'{}'});const d=await r.json().catch(()=>null);if(r.ok&&d)captured=d.captured_at||null;}catch(_){}
 if(atualizarEstado!==s)return;
 if(captured&&Date.parse(captured)>s.fim){atualizarFim(s,{captured});return;}
 setTimeout(()=>atualizarCopiaPasso(s),atualizarTempos.copia);
}
async function atualizarCopiaPasso(s){
 if(atualizarEstado!==s)return;
 let info=null;
 try{const r=await fetch(anuRota('copia'),{headers:{Accept:'application/json'}});info=r.ok?await r.json().catch(()=>null):null;}catch(_){}
 if(atualizarEstado!==s)return;
 const captured=info?.snapshot?.captured_at||null;
 if(info&&state&&typeof info==='object'){state.reference=info;if(typeof updateReferenceAge==='function')updateReferenceAge();}
 if(captured&&Date.parse(captured)>s.fim){atualizarFim(s,{captured});return;}
 if(Date.now()-s.desde>=atualizarTempos.copiaMax){atualizarFim(s,{atrasada:true,captured});return;}
 setTimeout(()=>atualizarCopiaPasso(s),atualizarTempos.copia);
}
// M-815 item 5: "N lidos · N novos · N vinculados · N continuam sem vínculo" e as contas com erro
// e o motivo de cada uma (o resultado das rodadas de depois da M-815 traz sem_vinculo).
function atualizarResumoNovo(r){
 const partes=[plural(Number(r.anuncios_lidos||0),'lido','lidos'),plural(Number(r.novos||0),'novo','novos'),plural(Number(r.vinculos_criados||0),'vinculado','vinculados')];
 if(Number(r.vinculos_movidos))partes.push(plural(Number(r.vinculos_movidos),'movido','movidos'));
 if(r.sem_vinculo!==null&&r.sem_vinculo!==undefined){const n=Number(r.sem_vinculo);partes.push(`${qty(n)} ${n===1?'continua':'continuam'} sem vínculo`);}
 let t=`Atualizar terminou: ${partes.join(' · ')}.`;
 const prob=Array.isArray(r.contas_com_problema)?r.contas_com_problema:[];
 if(prob.length)t+=` ${prob.length===1?'Conta com erro':'Contas com erro'}: ${prob.map(c=>`${String(c.conta??'').trim()} · ${anuPlataformaNome(c.plataforma,c.plataforma_nome)} (${c.resultado==='incompleta'?'incompleta: ':''}${String(c.motivo||(c.resultado==='pulada'?'pulada':c.resultado==='nao_lida'?'não lida':'erro')).replace(/\.$/,'')})`).join('; ')}.`;
 return t;
}
function atualizarResumo(job){
 const r=job?.result||{},contas=Number(r.contas??job?.total??0),feitas=Number(r.feitas??job?.processed??0);
 if(job?.status==='cancelled')return 'A atualização foi cancelada.';
 if(job?.status==='failed')return `A atualização não terminou: ${String(job.error||'erro no DaVinci').replace(/\.$/,'')}.`;
 if('sem_vinculo' in r)return atualizarResumoNovo(r);
 const t=`Atualizar terminou: ${qty(feitas)} de ${plural(contas,'conta','contas')} · ${plural(Number(r.vinculos_criados||0),'vínculo criado','vínculos criados')} · ${plural(Number(r.vinculos_movidos||0),'movido','movidos')}.`;
 return r.aviso?`${t} ${r.aviso}`:job?.error?`${t} ${job.error}`:t;
}
function atualizarFim(s,{erro='',captured=null,atrasada=false}={}){
 if(atualizarEstado!==s)return;
 atualizarEstado={fase:'',job_id:null,job:null,escopo:''};
 try{sessionStorage.removeItem(ATUALIZAR_KEY);}catch(_){}
 const partes=[erro||atualizarResumo(s.job)];
 if(!erro)partes.push(atrasada?`A cópia do DaVinci ainda não chegou${captured?` (a lista mostra a de ${anuWhen(captured)})`:''}; ela relê sozinha em até 1 hora.`:'A lista já mostra a leitura nova.');
 atualizarDesenhar();
 for(const fn of Object.values(atualizarOuvintes))try{fn();}catch(_){}
 message(partes.join(' '),!!erro||s.job?.status==='failed');
}
function atualizarFaixaTexto(s){
 if(s.fase==='copia')return '<span>Lendo a cópia do DaVinci…</span>';
 const j=s.job,r=j?.result||{};
 if(!j)return '<span>Começando a atualização…</span>';
 const total=Number(j.total??r.contas??0),feitas=Number(j.processed??r.feitas??0);
 const lendo=(Array.isArray(r.em_leitura)?r.em_leitura:[]).map(c=>`${String(c.conta??'').trim()} · ${anuPlataformaNome(c.plataforma,c.plataforma_nome)}`);
 const partes=[`Atualizando ${qty(feitas)} de ${plural(total,'conta','contas')}`];
 if(r.fase==='esperando_flex')partes.push('esperando o robô do Flex');
 if(lendo.length)partes.push(`lendo ${lendo.join(', ')}`);
 if(Number(r.anuncios_lidos))partes.push(`${qty(Number(r.anuncios_lidos))} anúncios lidos`);
 return `<progress max="${Math.max(1,total)}" value="${Math.min(feitas,Math.max(1,total))}" aria-label="Contas atualizadas"></progress><span>${esc(partes.join(' · '))}</span>`;
}
function atualizarFaixa(escopo){
 const on=!!atualizarEstado.fase;
 return `<div class="lst-faixa" data-atualizar-faixa="${esc(escopo)}" role="status" aria-live="polite"${on?'':' hidden'}>${on?atualizarFaixaTexto(atualizarEstado):''}</div>`;
}
// Só a faixa e o rótulo do botão: quem digita na busca ou num menu não perde nada a cada leitura.
function atualizarDesenhar(){
 const on=!!atualizarEstado.fase;
 document.querySelectorAll('[data-atualizar-faixa]').forEach(el=>{el.hidden=!on;el.innerHTML=on?atualizarFaixaTexto(atualizarEstado):'';});
 document.querySelectorAll('[data-atualizar-rotulo]').forEach(el=>{el.textContent=atualizarRotulo();});
}
atualizarAoTerminar('anuncios',()=>{anuKey=null;anuMarcaLimpar();if(anuOnTab())anuRender();});

// ─── Menus da linha (M-163): Vincular e Estoque virtual ─────────────────────────────────────────
// Um menu de 256px por vez, preso embaixo da célula e fora da moldura (position:fixed, posto por
// anuPopPlace depois de cada desenho). Fecham clicando fora, com Esc (o foco volta à célula) e ao
// rolar a lista. role=dialog: o desenho de cada minuto do modo consulta espera o menu fechar.
let anuPop=null,anuPopSeq=0,anuPopTyping=0,anuRenderedAt=0;
const anuPopRow=()=>anuPop?anuRowOf(anuPop.chave_id)||anuPop.row:null;
function anuPopHtml(){
 if(!anuPop)return '';
 return anuPop.tipo==='vincular'?anuVincularHtml(anuPop,anuPopRow()):anuVirtualHtml(anuPop);
}
function anuPopClose({focus=false,save=true}={}){
 const pop=anuPop;if(!pop)return;
 anuPop=null;anuPopSeq++;clearTimeout(anuPopTyping);
 document.querySelector('[data-lst-pop]')?.remove();
 document.querySelectorAll('[data-lst-anchor][aria-expanded=true]').forEach(b=>b.setAttribute('aria-expanded','false'));
 document.querySelectorAll('.lst-grid td.is-open').forEach(td=>td.classList.remove('is-open'));
 if(focus)anuRefocus(anuAnchor(pop.chave_id,pop.tipo));
 if(save&&pop.tipo==='virtual')anuVirtualSave(pop,{focus});
}
function anuPopPlace(){
 const box=document.querySelector('[data-lst-pop]');if(!box||!anuPop)return;
 const anchor=document.querySelector(anuAnchor(anuPop.chave_id,anuPop.tipo));
 // A linha saiu da página (outra cópia, outro filtro): o menu fecha logo depois deste desenho.
 if(!anchor){const pop=anuPop;setTimeout(()=>{if(anuPop===pop)anuPopClose();},0);return;}
 const r=(anchor.closest('td')||anchor).getBoundingClientRect(),w=document.documentElement.clientWidth||window.innerWidth||0,h=document.documentElement.clientHeight||window.innerHeight||0;
 const pw=box.offsetWidth||256,ph=box.offsetHeight||0;
 let left=Math.max(8,Math.min(r.left,w-pw-8)),top=r.bottom+4;
 if(ph&&h&&top+ph>h-8&&r.top-4-ph>=8)top=r.top-4-ph;
 box.style.left=`${Math.round(left)}px`;box.style.top=`${Math.round(top)}px`;
}

// Vincular (itens 1–4): o menu lê do ERP os produtos ATIVOS (GET /api/erp-local/anuncios/produtos),
// a sugestão e a busca inicial; escolha única: marcar vincula, desmarcar desfaz, e os dois fecham.
function anuVincularHtml(pop,row){
 const code=t=>`<span class="lst-code">${esc(t||ANU_DASH)}</span>`;
 const partes=[`Anúncio ${code(row.anuncio)}`];if(row.variacao)partes.push(`variação ${code(row.variacao)}`);partes.push(`Código no anúncio: ${code(row.sku_anuncio)}`);
 const antes=row.antes_sku?String(row.antes_sku):'';
 const notas=[`<p class="lst-pop-note" data-lst-vinc-anuncio>${partes.join(' · ')}</p>`];
 if(antes)notas.push(`<p class="lst-pop-note">${esc(/^Antes:/.test(antes)?antes:`Antes: ${antes} (produto excluído).`)}</p>`);
 if(pop.sugestao?.sku)notas.push(`<p class="lst-pop-note lst-pop-tip" data-lst-vinc-sugestao>Sugestão: ${code(pop.sugestao.sku)} tem o mesmo código do anúncio, só muda a pontuação.</p>`);
 if(row.desfeito_a_mao&&row.situacao!=='Vinculado')notas.push('<p class="lst-pop-note">Para voltar, marque o produto de novo.</p>');
 return `<div class="lst-pop" data-lst-pop="vincular" role="dialog" aria-label="Vincular a um produto"><div class="lst-pop-title">Vincular a um produto</div>${notas.join('')}<label class="lst-pop-search">${catalogBarIcons.search}<input data-lst-vinc-q data-lst-focus="vinc-q" value="${esc(pop.q)}" maxlength="${LST_QUERY_MAX}" placeholder="Buscar por SKU ou descrição..." aria-label="Buscar por SKU ou descrição" autocomplete="off"></label><div class="lst-pop-list" data-lst-vinc-list>${anuVincularItems(pop,row)}</div><p class="lst-pop-foot${pop.enterErro?' is-erro':''}" data-lst-vinc-foot aria-live="polite">${esc(anuVincularFoot(pop))}</p></div>`;
}
// O produto do vínculo fica no alto, marcado, mesmo fora da busca (é desmarcando que se desfaz).
function anuVincularItems(pop,row){
 const atual=row?.situacao==='Vinculado'&&row.produto_id?String(row.produto_id):'';
 let itens=Array.isArray(pop.itens)?[...pop.itens]:[];
 if(atual&&pop.itens&&!itens.some(i=>String(i.id)===atual))itens=[{id:atual,sku:row.produto_sku,nome:row.produto_nome},...itens];
 return itens.map(i=>`<label class="lst-pop-item"><input type="checkbox" data-lst-vinc-item="${esc(i.id)}" ${String(i.id)===atual?'checked':''}><span class="lst-pop-sku">${esc(i.sku)}</span><span class="lst-pop-nome"${anuTip(i.nome)}>${esc(i.nome)}</span></label>`).join('');
}
// M-274 item 9: com a lista inteira, como achar o produto (marcar ou o código inteiro com Enter). O Enter
// recusado deixa o rodapé em vermelho até a pessoa digitar de novo.
const ANU_VINC_TODOS='Só aparecem códigos cadastrados na tabela de produtos. Marque na lista ou digite o código inteiro e aperte Enter.';
function anuVincularFoot(pop){
 if(pop.enterErro)return pop.enterErro;
 if(pop.erro)return pop.erro;
 if(!pop.itens)return 'Carregando os produtos…';
 if(!pop.itens.length)return 'Nenhum produto com essa busca.';
 return pop.total>pop.mostrando?`Mostrando ${qty(pop.mostrando)} de ${qty(pop.total)} produtos ativos. Digite para achar outro.`:ANU_VINC_TODOS;
}
function anuVincularPaint(pop){
 if(anuPop!==pop)return;
 const row=anuPopRow(),list=document.querySelector('[data-lst-vinc-list]'),foot=document.querySelector('[data-lst-vinc-foot]');
 if(list)list.innerHTML=anuVincularItems(pop,row);if(foot){foot.textContent=anuVincularFoot(pop);foot.classList.toggle('is-erro',!!pop.enterErro);}
 const tip=document.querySelector('[data-lst-vinc-sugestao]');
 if(pop.sugestao?.sku&&!tip)anuRender();
}
function anuVincularOpen(chave){
 const row=anuRowOf(chave);if(!row)return;
 anuMenuClose();atualizarFechar();anuPopClose();
 anuPop={tipo:'vincular',chave_id:chave,row,q:'',itens:null,total:0,mostrando:0,sugestao:null,erro:'',editado:false,seq:0,enterErro:'',enterSeq:0};
 anuRender();
 const box=document.querySelector('[data-lst-vinc-q]');if(box)box.focus();
 anuVincularSearch(anuPop,null,true);
}
async function anuVincularSearch(pop,q,first){
 const seq=++pop.seq,p=new URLSearchParams({chave_id:pop.chave_id});if(q!==null)p.set('q',String(q).slice(0,LST_QUERY_MAX));
 let d=null,erro='';
 try{
  const r=await fetch(anuRota('produtos')+'?'+p,{headers:{Accept:'application/json'}});d=await r.json().catch(()=>null);
  if(!r.ok||!d||!Array.isArray(d.itens))throw new Error(d?.message||'Não foi possível ler os produtos.');
 }catch(e){erro=e?.message||'Não foi possível ler os produtos.';d=null;}
 if(anuPop!==pop||pop.seq!==seq)return;
 pop.erro=erro;
 if(d){
  if(first){pop.sugestao=d.sugestao&&d.sugestao.sku?d.sugestao:null;pop.busca_inicial=String(d.busca_inicial??'');}
  // M-163 item 2: a busca já vem com o SKU da sugestão (ou o do anúncio até o primeiro ".", "-",
  // "+" ou espaço; no "Vinculado", o SKU atual), com o cursor no fim. Quem já digitou não perde.
  if(first&&!pop.editado&&pop.busca_inicial&&pop.busca_inicial!==(q??'')){
   pop.q=pop.busca_inicial;
   const box=document.querySelector('[data-lst-vinc-q]');if(box){box.value=pop.q;box.focus();box.setSelectionRange?.(pop.q.length,pop.q.length);}
   if(pop.sugestao)anuRender();
   anuVincularSearch(pop,pop.q,false);return;
  }
  pop.itens=d.itens;pop.total=Number(d.total??d.itens.length);pop.mostrando=Number(d.mostrando??d.itens.length);
 }else if(!pop.itens)pop.itens=[];
 anuVincularPaint(pop);
}
// M-274 itens 7 e 8: Enter na busca do Vincular pede ao ERP o produto de código igual ao texto (exato=1). Código
// inteiro de produto ativo (maiúscula e espaço nas pontas não contam; a tela confere): vincula como se marcasse;
// se já é o da linha, só fecha. Senão o menu fica, com o foco na busca, o rodapé em vermelho (o motivo do ERP)
// e a lista seguindo o texto. Sem digitar, só a sugestão vincula; texto vazio, nada. Enter cancela a espera de
// 250 ms; a resposta não vale com o texto mudado ou o menu fechado.
const ANU_ENTER_MOTIVO={inativo:'Este código está inativo na tabela de produtos. Nada foi gravado.',sem_copia:'Este código ainda não chegou à cópia do DaVinci. Nada foi gravado.'};
const ANU_ENTER_NAO='Código não cadastrado na tabela de produtos. Nada foi gravado.';
async function anuVincularEnter(pop,text){
 const row=anuPopRow();if(!row||anuBusy.has(row.chave_id))return;
 if(!pop.editado&&!pop.sugestao?.sku)return;
 const raw=pop.q,q=String(text??'').trim();if(!q)return;
 clearTimeout(anuPopTyping);
 const seq=++pop.enterSeq,p=new URLSearchParams({chave_id:pop.chave_id,q:q.slice(0,LST_QUERY_MAX),exato:'1'});
 let d=null,erro='';
 try{
  const r=await fetch(anuRota('produtos')+'?'+p,{headers:{Accept:'application/json'}});d=await r.json().catch(()=>null);
  if(!r.ok||!d||!Array.isArray(d.itens))throw new Error(d?.message||'Não foi possível ler os produtos.');
 }catch(e){erro=e?.message||'Não foi possível ler os produtos.';d=null;}
 if(anuPop!==pop||pop.enterSeq!==seq||pop.q!==raw||anuBusy.has(row.chave_id))return;
 if(!d){pop.erro=erro;anuVincularPaint(pop);return;}
 const item=d.itens.find(i=>anuNorm(i?.sku)===anuNorm(q));
 if(item){
  const atual=anuPopRow()||row,mesmo=atual.situacao==='Vinculado'&&!!atual.produto_id&&String(atual.produto_id)===String(item.id);
  anuPopClose({focus:true,save:false});
  if(!mesmo)anuLink(atual,item,{focus:true});
  return;
 }
 pop.enterErro=ANU_ENTER_MOTIVO[d.motivo]||ANU_ENTER_NAO;
 anuVincularPaint(pop);
 const box=document.querySelector('[data-lst-vinc-q]');if(box&&document.activeElement!==box)box.focus();
 anuVincularSearch(pop,pop.q,false);
}
const anuVariation=v=>v===null||v===undefined||v===''?null:String(v);
// A linha depois da gravação, com o vínculo que a rota devolveu (VinculoOut).
function anuLinkedFields(row,v){
 const manual=v.origem==='manual',sku=v.produto_sku??null;
 return {situacao:v.situacao||(v.produto_situacao==='E'?'Sem vínculo':'Vinculado'),produto_id:v.product_id??null,produto_sku:sku,produto_nome:v.produto_nome??null,produto_situacao:v.produto_situacao??null,
  link_id:v.id??null,origem:v.origem??null,estoque_anuncio:v.stock??row.estoque_anuncio,estoque_fonte:'enviado',last_sync_status:v.last_sync_status??null,last_sync_at:v.last_sync_at??null,
  virtual_ligado:v.estoque_virtual_ligado===undefined?!!row.virtual_ligado:!!v.estoque_virtual_ligado,virtual:v.estoque_virtual===undefined?row.virtual:v.estoque_virtual,
  sku_diferente:!manual&&!!v.external_sku&&!!sku&&String(v.external_sku).trim().toLowerCase()!==String(sku).trim().toLowerCase(),
  desfeito_a_mao:false,antes_sku:v.produto_situacao==='E'?sku:null,motivo:null};
}
// M-710: os números do servidor da linha vinculada ou desfeita agora (Estoque produto, Estoque Flex e Flex, os
// mesmos da lista: GET /api/erp-local/anuncios/venda, ou /api/estoque-anuncios/venda fora do nível completo; só lê),
// na sobreposição (campos.venda). O Flex lido na loja é
// do anúncio e fica o da cópia. null = sem resposta do ERP: na gravação os três ficam "—"; na releitura, ficam os de antes.
const ANU_VENDA_VAZIA={estoque_produto:null,sem_registro_estoque:false,estoque_flex:null,flex:null};
async function anuVendaLer(row,campos){
 const sku=campos.situacao==='Vinculado'&&campos.produto_sku||'';
 try{
  const p=new URLSearchParams({produto_sku:String(sku),integration_id:String(row.chave?.integration_id??row.integration_id??'')});
  const r=await fetch(anuRota('venda')+'?'+p,{headers:{Accept:'application/json'}}),d=r.ok?await r.json().catch(()=>null):null;
  if(!d||typeof d!=='object')return null;
  return {estoque_produto:anuNum(d.estoque_produto),sem_registro_estoque:d.sem_registro_estoque===true,armazem_flex:d.armazem_flex??null,estoque_flex:anuNum(d.estoque_flex),flex:d.flex??null};
 }catch(_){return null;}
}
// A cada leitura da lista (o state novo, o Atualizar, outra página), as linhas da página vinculadas ou desfeitas agora
// releem os números delas: os da lista e os delas são da mesma hora. Uma volta de cada vez; um desenho no fim.
let anuVendaSeq=0;
async function anuVendaReler(){
 const seq=++anuVendaSeq,vez=(anuData?.rows||[]).map(r=>[r,anuOverlay.get(r.chave_id)]).filter(([,o])=>o?.campos?.venda);
 if(!vez.length)return;
 const lidas=await Promise.all(vez.map(([r,o])=>anuVendaLer(r,{...r,...o.campos})));
 if(seq!==anuVendaSeq)return;
 let mudou=false;
 vez.forEach(([r,o],i)=>{if(lidas[i]&&anuOverlay.get(r.chave_id)===o){o.campos.venda=lidas[i];mudou=true;}});
 if(mudou&&anuOnTab())anuRender();
}
const anuNotes=r=>[...new Set([r?.aviso,...(Array.isArray(r?.avisos)?r.avisos:[])].filter(Boolean).map(String))];
// Cada gravação envia o estoque na hora (EnvioOut da rota): fora o "ok", a mensagem diz que o número não
// foi para a loja agora, e com o detalhe do DaVinci. "falhou" (o vínculo ficou gravado, o envio deu
// exceção) e erro de envio aparecem como erro.
const ANU_ENVIO={skipped:'o envio foi pulado',retryable:'o envio deu erro e vai ser tentado de novo',fatal:'o envio deu erro',
 requires_review:'o envio está esperando revisão',pending:'o envio ainda não saiu',nao_enviado:'o envio não passou por este anúncio'};
function anuEnvioNote(envio){
 const status=String(envio?.status||'');if(!status||status==='ok')return null;
 const detalhe=String(envio.detalhe||'').trim().replace(/\.+$/,'');
 if(status==='falhou')return {texto:`${detalhe||'O vínculo foi gravado, mas o envio do estoque falhou'}.`,erro:true};
 const porque=ANU_ENVIO[status]||`o envio voltou com "${status}"`,extra=detalhe&&status!=='nao_enviado'?` (${detalhe})`:'';
 return {texto:`O estoque não foi enviado à conta agora: ${porque}${extra}.`,erro:status==='retryable'||status==='fatal'};
}
// Vincular num "Nada a vincular" ou "Produto não encontrado" (M-812): a linha muda na hora, mas a lista de sempre
// (sem o filtro de Situação) só passa a trazer o anúncio com a cópia nova. A mensagem avisa.
const ANU_FORA_VINCULADO='O anúncio só entra na lista na próxima leitura da cópia do DaVinci (em até 1 hora); até lá continua contado fora da lista.';
async function anuLink(row,item,{focus=false}={}){
 // A linha da cópia é lida antes de a rota responder: até lá a pessoa pode ter trocado de página.
 const copia=anuCopyRow(row.chave_id)||row;
 anuBusy.set(row.chave_id,'sku');anuRender();
 try{
  const k=row.chave,r=await davinciPost('/api/vinculos/manual',{integration_id:k.integration_id,external_id:k.external_id,variation_id:anuVariation(k.variation_id),product_id:item.id});
  const v=r.vinculo||{},campos=anuLinkedFields(row,v);
  // Quem decide a lista é o ERP, pela cópia: até a próxima, este anúncio ainda está fora da lista para ele.
  const fora=campos.situacao==='Vinculado'&&ANU_FORA_SITUACOES.has(copia.situacao);
  campos.venda=await anuVendaLer(row,campos)??ANU_VENDA_VAZIA;
  anuOverlaySet(row,campos,v.updated_at||v.origem_em);
  const envio=anuEnvioNote(r.envio);
  message([`Vinculado a ${v.produto_sku||item.sku}${v.origem==='manual'?' (manual)':''}.`,...anuNotes(r),...(envio?[envio.texto]:[]),...(fora?[ANU_FORA_VINCULADO]:[])].join(' '),!!envio?.erro);
 }catch(e){message(e?.message||'O DaVinci não aceitou agora. Tente de novo.',true);}
 finally{anuBusy.delete(row.chave_id);if(anuOnTab()){anuRender();if(focus)anuRefocus(anuAnchor(row.chave_id,'vincular'));}}
}
async function anuUnlink(row,{focus=false}={}){
 // Lida antes de a rota responder, como no anuLink (a busca só enxerga a página que está na tela).
 const copia=anuCopyRow(row.chave_id);
 anuBusy.set(row.chave_id,'sku');anuRender();
 try{
  const k=row.chave,r=await davinciPost('/api/vinculos/manual/desfazer',{integration_id:k.integration_id,external_id:k.external_id,variation_id:anuVariation(k.variation_id)});
  const v=r.vinculo;
  const campos=v?anuLinkedFields(row,v):{situacao:'Sem vínculo',motivo:null,produto_id:null,produto_sku:null,produto_nome:null,produto_situacao:null,link_id:null,origem:null,sku_diferente:false,virtual_ligado:false,virtual:null,antes_sku:null,
   estoque_anuncio:r.estoque_no_anuncio??row.estoque_anuncio};
  campos.situacao=r.situacao||campos.situacao;campos.desfeito_a_mao=!!r.desfeito_a_mao;
  // A rota do DaVinci só conhece "Sem vínculo": sem produto vivo de volta, vale a Situação (e o motivo)
  // que o ERP deu a este anúncio na cópia ("Anúncio desativado", "Produto não encontrado", "Nada a vincular"),
  // quando ela não era "Vinculado". Menos o desfeito à mão que a cópia deixava fora da lista ("Produto não
  // encontrado", "Nada a vincular"): pela regra do ERP ele fica "Sem vínculo" (é o que a rota respondeu), à
  // vista, para a pessoa marcar o produto de novo.
  if(campos.situacao!=='Vinculado'&&copia&&copia.situacao&&copia.situacao!=='Vinculado'&&!(campos.desfeito_a_mao&&ANU_FORA_SITUACOES.has(copia.situacao))){campos.situacao=copia.situacao;campos.motivo=copia.motivo??null;}
  campos.venda=await anuVendaLer(row,campos)??ANU_VENDA_VAZIA;
  anuOverlaySet(row,campos,v?.updated_at);
  const head=r.acao==='ja_sem_vinculo'?'Este anúncio já estava sem vínculo.':r.acao==='voltou_ao_excluido'?`Vínculo desfeito: o anúncio voltou a ${v?.produto_sku||'o produto excluído'} (produto excluído) e recebe 0.`:'Vínculo desfeito.';
  const envio=anuEnvioNote(r.envio);
  message([head,...(r.desfeito_a_mao?['Para voltar, marque o produto de novo.']:[]),...anuNotes(r),...(envio?[envio.texto]:[])].join(' '),!!envio?.erro);
 }catch(e){message(e?.message||'O DaVinci não aceitou agora. Tente de novo.',true);}
 finally{anuBusy.delete(row.chave_id);if(anuOnTab()){anuRender();if(focus)anuRefocus(anuAnchor(row.chave_id,'vincular'));}}
}

// Estoque virtual (item 6): a caixinha, o "Número" (88×28, travado até marcar; inteiro, 0 ou mais,
// aceita "1.000") e as notas. Grava pela rota do DaVinci ao fechar o menu ou com Enter, nunca a cada
// tecla (cada gravação envia estoque à loja). O X ("sem o virtual") vem da rota: GET ao abrir (a cópia
// só tem o número limitado) e a resposta da gravação; sem resposta, o último envio, e a nota diz.
function anuInteger(text){
 const t=String(text??'').trim().replace(/\s+/g,'');
 if(!t)return {vazio:true};
 if(/^-/.test(t))return {erro:'O número não pode ser negativo: informe 0 ou mais.'};
 const n=/^\d{1,3}(\.\d{3})+$/.test(t)?Number(t.replace(/\./g,'')):/^\d+$/.test(t)?Number(t):null;
 if(n===null)return {erro:`O número é inteiro, de peças: ${t} não vale.`};
 if(!Number.isSafeInteger(n)||n>2147483647)return {erro:'O número é grande demais.'};
 return {n};
}
function anuVirtualHtml(pop){
 return `<div class="lst-pop lst-pop-virtual" data-lst-pop="virtual" role="dialog" aria-label="Estoque virtual"><label class="lst-pop-line"><input type="checkbox" data-lst-virtual-on data-lst-focus="virtual-on" ${pop.ligado?'checked':''}>Estoque virtual</label><label class="lst-pop-number"><span>Número</span><input data-lst-virtual-n data-lst-focus="virtual-n" value="${esc(pop.numero)}" inputmode="numeric" maxlength="13" placeholder="0" autocomplete="off" aria-label="Número do estoque virtual" ${pop.ligado?'':'disabled'}></label><p class="lst-pop-note">O anúncio recebe o menor entre o que receberia e este número.</p><p class="lst-pop-note" data-lst-virtual-x>${esc(anuVirtualText(pop))}</p><p class="lst-pop-note lst-pop-fonte" data-lst-virtual-fonte>${esc(anuVirtualSource(pop))}</p><p class="lst-pop-erro" data-lst-virtual-erro role="alert"${pop.erro?'':' hidden'}>${esc(pop.erro)}</p></div>`;
}
function anuVirtualText(pop){
 if(pop.carregando)return 'Lendo o que o anúncio recebe…';
 const x=pop.sem===null?ANU_DASH:qty(pop.sem);
 if(!pop.ligado)return `Hoje o anúncio recebe ${x}.`;
 const n=anuInteger(pop.numero),y=n.n===undefined||pop.sem===null?ANU_DASH:qty(Math.max(0,Math.min(pop.sem,n.n)));
 return `Sem o virtual o anúncio recebe ${x}; com ele, recebe ${y}.`;
}
function anuVirtualSource(pop){
 if(pop.carregando)return '';
 if(pop.fonte==='davinci')return 'O número sem o virtual foi lido agora no DaVinci.';
 return pop.sem===null?'O DaVinci não respondeu agora: o número sem o virtual aparece ao reabrir.':'O DaVinci não respondeu agora: o número é o do último envio.';
}
function anuVirtualPaint(pop){
 if(anuPop!==pop)return;
 const x=document.querySelector('[data-lst-virtual-x]'),f=document.querySelector('[data-lst-virtual-fonte]'),n=document.querySelector('[data-lst-virtual-n]'),e=document.querySelector('[data-lst-virtual-erro]');
 if(x)x.textContent=anuVirtualText(pop);if(f)f.textContent=anuVirtualSource(pop);if(n)n.disabled=!pop.ligado;
 if(e){e.textContent=pop.erro||'';e.hidden=!pop.erro;}
}
function anuVirtualOpen(chave){
 const row=anuRowOf(chave);if(!row||!row.link_id)return;
 anuMenuClose();atualizarFechar();anuPopClose();
 const numero=anuNum(row.virtual);
 anuPop={tipo:'virtual',chave_id:chave,row,link_id:String(row.link_id),ligado:!!row.virtual_ligado,numero:numero===null?'':String(numero),orig:{ligado:!!row.virtual_ligado,numero},sem:null,fonte:'',carregando:true,erro:'',editado:false};
 anuRender();
 document.querySelector(anuPop.ligado?'[data-lst-virtual-n]':'[data-lst-virtual-on]')?.focus();
 anuVirtualRead(anuPop);
}
async function anuVirtualRead(pop){
 let d=null;
 try{const r=await fetch(`/api/product-links/${encodeURIComponent(pop.link_id)}/estoque-virtual`,{credentials:'same-origin',headers:{Accept:'application/json'}});d=r.ok?await r.json().catch(()=>null):null;}catch(_){}
 if(anuPop!==pop)return;
 pop.carregando=false;
 if(d&&typeof d==='object'){
  pop.fonte='davinci';pop.sem=anuNum(d.sem_virtual);
  pop.orig={ligado:!!d.ligado,numero:anuNum(d.numero)};
  if(!pop.editado){pop.ligado=!!d.ligado;pop.numero=d.numero===null||d.numero===undefined?'':String(d.numero);const on=document.querySelector('[data-lst-virtual-on]'),n=document.querySelector('[data-lst-virtual-n]');if(on)on.checked=pop.ligado;if(n)n.value=pop.numero;}
 }else{pop.fonte='copia';pop.sem=pop.row.virtual_ligado?null:anuNum(pop.row.estoque_anuncio);}
 anuVirtualPaint(pop);
}
// {nada} sem mudança; {erro} número que a rota recusaria; {corpo} o que vai à rota.
function anuVirtualRequest(pop){
 if(!pop.ligado)return pop.orig.ligado?{corpo:{ligado:false,numero:null}}:{nada:true};
 const n=anuInteger(pop.numero);
 if(n.vazio)return {erro:'Para ligar o estoque virtual, informe o número (0 ou mais).'};
 if(n.erro)return {erro:n.erro};
 if(pop.orig.ligado&&pop.orig.numero===n.n)return {nada:true};
 return {corpo:{ligado:true,numero:n.n}};
}
async function anuVirtualSave(pop,{enter=false,focus=enter}={}){
 const ask=anuVirtualRequest(pop);
 if(ask.nada){if(enter)anuPopClose({focus:true,save:false});return;}
 if(ask.erro){
  if(enter&&anuPop===pop){pop.erro=ask.erro;anuVirtualPaint(pop);return;}
  message(`Estoque virtual não gravado: ${ask.erro}`,true);return;
 }
 if(enter&&anuPop===pop)anuPopClose({focus:true,save:false});
 const row=anuRowOf(pop.chave_id)||pop.row;
 anuBusy.set(row.chave_id,'estoque');if(anuOnTab())anuRender();
 try{
  const r=await davinciPost(`/api/product-links/${encodeURIComponent(pop.link_id)}/estoque-virtual`,ask.corpo);
  const v=r.vinculo||{},ligado=r.ligado??ask.corpo.ligado;
  anuOverlaySet(row,{estoque_anuncio:v.stock??row.estoque_anuncio,estoque_fonte:'enviado',last_sync_status:v.last_sync_status??row.last_sync_status,last_sync_at:v.last_sync_at??row.last_sync_at,
   virtual_ligado:!!ligado,virtual:r.numero??v.estoque_virtual??ask.corpo.numero??row.virtual},v.estoque_virtual_em||v.updated_at);
  const x=anuNum(r.sem_virtual),y=anuNum(r.com_virtual),fx=x===null?ANU_DASH:qty(x),fy=y===null?ANU_DASH:qty(y);
  const head=ligado?`Estoque virtual ligado em ${qty(r.numero??ask.corpo.numero)}: sem o virtual o anúncio recebe ${fx}; com ele, recebe ${fy}.`:`Estoque virtual desligado: hoje o anúncio recebe ${fx}.`;
  message([head,...anuNotes(r)].join(' '));
 }catch(e){message(`Estoque virtual não gravado: ${e?.message||'o DaVinci não aceitou agora.'}`,true);}
 finally{anuBusy.delete(row.chave_id);if(anuOnTab()){anuRender();if(focus)anuRefocus(anuAnchor(row.chave_id,'virtual'));}}
}

// ─── Desenho, foco e eventos ─────────────────────────────────────────────────────────────────────
// Redesenha mantendo o foco (e o cursor) onde a pessoa estava: um campo (data-lst-focus), uma caixa
// de um menu ou um botão da aba. A resposta do ERP chega depois e redesenha de novo: o foco fica.
const ANU_FOCUS_ATTRS=['data-lst-focus','data-lst-option','data-lst-cod','data-lst-column','data-lst-layout-filter','data-lst-all','data-lst-none','data-lst-filtrar-all','data-lst-filtrar-none','data-lst-layout-all','data-lst-layout-none','data-lst-ordem-original','data-lst-menu','data-lst-anchor','data-lst-page','data-lst-excel','data-lst-fora-mostrar','data-lst-fora-voltar','data-lst-vinc-item','data-atualizar-modo','data-atualizar-conta','data-atualizar-menu','data-atualizar-go','data-atualizar-numero','data-lst-marca','data-lst-marca-todos','data-lst-excluir','data-lst-lixeira'];
function anuFocusOf(el){
 if(!el||el===document.body||!el.getAttribute)return '';
 const attr=ANU_FOCUS_ATTRS.find(a=>el.hasAttribute(a));if(!attr)return '';
 const value=['data-lst-option','data-lst-cod','data-atualizar-modo'].includes(attr)?`[value="${anuSel(el.value)}"]`:'';
 return `[${attr}="${anuSel(el.getAttribute(attr))}"]${value}`;
}
// Quem digita na busca da barra não perde o que digitou: a barra é refeita com a busca já enviada, e o
// texto da caixa (ainda na espera de 250 ms) volta ao campo novo; a busca dele sai no fim da espera.
const LST_QUERY_BOX='form[data-lst-bar] [name=query]';
function anuRender(){
 const a=document.activeElement,selector=anuFocusOf(a);let pos=null;
 if(selector&&a.dataset.lstFocus)try{pos=[a.selectionStart,a.selectionEnd];}catch(_){}
 const typed=selector&&a.matches?.(LST_QUERY_BOX)?a.value:null;
 // M-274: o menu Layout e as listas de código voltam à rolagem em que estavam.
 const rolagens=[...document.querySelectorAll('[data-lst-menu-box=layout],[data-lst-cod-list]')].map(el=>[el.dataset.lstCodList?`[data-lst-cod-list="${el.dataset.lstCodList}"]`:'[data-lst-menu-box=layout]',el.scrollTop]);
 render();
 for(const [sel,top] of rolagens){const el=document.querySelector(sel);if(el&&top)el.scrollTop=top;}
 if(!selector)return;
 const el=document.querySelector(selector);if(!el||el.disabled)return;
 if(typed!==null&&el.matches(LST_QUERY_BOX))el.value=typed;
 el.focus();if(pos&&pos[0]!==null&&pos[0]!==undefined)try{el.setSelectionRange(pos[0],pos[1]);}catch(_){}
}
function anuRefocus(selector){if(selector)document.querySelector(selector)?.focus();}
const anuOpt=(attr,key,value)=>`[${attr}="${key}"]${value===undefined?'':`[value="${anuSel(value)}"]`}`;
function anuMenuClose(){
 if(!anuMenu)return;
 anuMenu='';document.querySelector('[data-lst-menu-box]')?.remove();
 document.querySelectorAll('[data-lst-menu]').forEach(b=>b.setAttribute('aria-expanded','false'));
}
function anuCloseAll(){anuMenuClose();atualizarFechar();anuPopClose();}
// Depois de cada desenho (app.js render), nas abas Anúncios e Produto x Anúncio: a largura da tabela
// (a soma das colunas à vista; a moldura rola para o lado), os menus da barra dentro da janela e o menu
// da linha embaixo da célula. A largura é a exata, não só a mínima: com o width:100% do .p2-grid, em tela
// larga o navegador espalharia a sobra por todas as colunas e as larguras do pedido não valeriam.
function anunciosAfterRender(){
 if(page!=='products'||editingProduct||!lstNaAba())return;
 anuRenderedAt=performance.now();
 const table=document.querySelector('table.lst-grid');
 if(table){const px=lstT().minWidth();table.style.minWidth=`${px}px`;table.style.width=px?`${px}px`:'';lstT().ajustar?.(table);const available=table.parentElement?.clientWidth||0;table.classList.toggle('pxa-description-scrolls',table.classList.contains('pxa-grid')&&available>0&&pxaNomeLargura()>available-100);}
 // A moldura volta à rolagem para o lado em que estava (cada desenho troca a tabela inteira).
 const frame=document.querySelector('[data-lst-frame]'),left=lstFrameLeft[productsView];if(frame&&left)frame.scrollLeft=left;
 const box=document.querySelector('[data-lst-menu-box],[data-atualizar-box]');
 if(box){box.style.transform='';const r=box.getBoundingClientRect(),w=document.documentElement.clientWidth;if(r.width&&w){let dx=0;if(r.right>w-8)dx=w-8-r.right;if(r.left+dx<8)dx=8-r.left;if(dx)box.style.transform=`translateX(${Math.round(dx)}px)`;}}
 anuPopPlace();
}
document.addEventListener('click',e=>{
 const view=e.target.closest('[data-products-view]');
 if(view){anuCloseAll();productsView=view.dataset.productsView;render();return;}
 if(page!=='products'||editingProduct||!lstNaAba())return;
 // Clique fora fecha o que está aberto (sem redesenhar: o clique segue para onde foi).
 if(anuMenu&&!e.target.closest('[data-lst-menu-wrap]'))anuMenuClose();
 if(atualizarAberto&&!e.target.closest('[data-atualizar-wrap]'))atualizarFechar();
 if(anuPop&&!e.target.closest('[data-lst-pop]')&&!e.target.closest(anuAnchor(anuPop.chave_id,anuPop.tipo)))anuPopClose();
 const atualizar=e.target.closest('[data-atualizar-menu]');
 if(atualizar){const escopo=atualizar.dataset.atualizarMenu;if(atualizarAberto===escopo){atualizarFechar();return;}anuMenuClose();anuPopClose();atualizarAbrir(escopo);return;}
 const go=e.target.closest('[data-atualizar-go]');if(go){if(!go.disabled)atualizarIr(go.dataset.atualizarGo);return;}
 const menu=e.target.closest('[data-lst-menu]');
 if(menu){
  const key=menu.dataset.lstMenu;
  if(anuMenu===key)anuMenu='';
  else{atualizarFechar();anuPopClose();anuMenu=key;if(key==='layout')anuLayoutOpen=new Set();if(key==='conta')anuContaBusca='';}
  anuRender();if(anuMenu==='conta')anuRefocus('[data-lst-contas-q]');return;
 }
 // M-710: o "Marcar todas · Limpar" do Filtrar vale para os dois grupos (Estoque Flex e Flex).
 const filtrar=e.target.closest('[data-lst-filtrar-all],[data-lst-filtrar-none]');
 if(filtrar){
  const on=filtrar.matches('[data-lst-filtrar-all]');
  for(const key of ANU_FLEX_FILTROS)anuOff[key]=on?new Set():new Set(anuOptions(key).map(([v])=>v));
  lstFilterChanged(anuTab,on?'[data-lst-filtrar-all]':'[data-lst-filtrar-none]');return;
 }
 const all=e.target.closest('[data-lst-all],[data-lst-none]');
 if(all){
  const t=lstT(),on=all.matches('[data-lst-all]'),key=all.dataset.lstAll||all.dataset.lstNone;
  if(t.codes?.[key]){anuCodTodos(key,on);return;}
  const values=(key==='conta'&&all.dataset.lstScope==='bar'?lstContaOptions(t):t.options(key)).map(([v])=>v),off=new Set(t.off[key]);
  for(const v of values)if(on)off.delete(v);else off.add(v);
  t.off[key]=off;lstFilterChanged(t,anuOpt(on?'data-lst-all':'data-lst-none',key));return;
 }
 const columns=e.target.closest('[data-lst-layout-all],[data-lst-layout-none]');
 if(columns){const t=lstT(),on=columns.matches('[data-lst-layout-all]');t.set(t.columns.map(c=>c.key),on);anuRender();anuRefocus(on?'[data-lst-layout-all]':'[data-lst-layout-none]');return;}
 const filter=e.target.closest('[data-lst-layout-filter]');
 if(filter){
  const t=lstT(),key=filter.dataset.lstLayoutFilter,abre=!anuLayoutOpen.has(key),codes=(t.layoutFilters[key]||[]).filter(k=>t.codes?.[k]);
  if(abre)anuLayoutOpen.add(key);else anuLayoutOpen.delete(key);
  if(abre)codes.forEach(anuCodAbrir);
  anuRender();anuRefocus(anuOpt('data-lst-layout-filter',key));
  if(abre)codes.forEach(anuCodLer);
  return;
 }
 const pager=e.target.closest('[data-lst-page]');
 if(pager){if(pager.disabled)return;lstT().page(Number(pager.dataset.lstPage));anuRender();return;}
 if(e.target.closest('[data-lst-excel]')){lstT().excel();return;}
 if(e.target.closest('[data-lst-retry]')){lstT().retry();anuRender();return;}
 if(e.target.closest('[data-lst-fora-mostrar]')){anuForaMostrar();return;}
 if(e.target.closest('[data-lst-marca-limpar]')){anuMarcaLimpar();anuRender();anuRefocus('[data-lst-marca-todos]');return;}
 const excluir=e.target.closest('[data-lst-excluir]');if(excluir){if(!excluir.disabled)anuExcluirAbrir();return;}
 if(e.target.closest('[data-lst-lixeira]')){anuLixeiraAbrir();return;}
 if(e.target.closest('[data-lst-fora-voltar]')){anuForaVoltar();return;}
 const link=e.target.closest('[data-lst-vincular]');
 if(link){const chave=link.dataset.lstVincular;if(anuPop?.tipo==='vincular'&&anuPop.chave_id===chave){anuPopClose();return;}anuVincularOpen(chave);return;}
 const virtual=e.target.closest('[data-lst-virtual]');
 if(virtual){const chave=virtual.dataset.lstVirtual;if(anuPop?.tipo==='virtual'&&anuPop.chave_id===chave){anuPopClose();return;}anuVirtualOpen(chave);return;}
});
document.addEventListener('change',e=>{
 if(page!=='products'||editingProduct||!lstNaAba())return;
 const marca=e.target.closest('[data-lst-marca]');
 if(marca){anuMarcar([marca.dataset.lstMarca],marca.checked);anuRender();return;}
 if(e.target.matches('[data-lst-marca-todos]')){anuMarcar(anuRows().map(r=>r.chave_id),e.target.checked);anuRender();return;}
 const cod=e.target.closest('[data-lst-cod]');
 if(cod&&anuCodigos[cod.dataset.lstCod]){if(!anuCodMarcar(cod.dataset.lstCod,cod.value,cod.checked))cod.checked=!cod.checked;return;}
 const option=e.target.closest('[data-lst-option]');
 if(option){const t=lstT(),key=option.dataset.lstOption,off=new Set(t.off[key]);if(option.checked)off.delete(option.value);else off.add(option.value);t.off[key]=off;lstFilterChanged(t,anuOpt('data-lst-option',key,option.value));return;}
 const column=e.target.closest('[data-lst-column]');
 if(column){lstT().set([column.dataset.lstColumn],column.checked);anuRender();anuRefocus(anuOpt('data-lst-column',column.dataset.lstColumn));return;}
 const modo=e.target.closest('[data-atualizar-modo]');
 if(modo){if(atualizarMenu&&modo.checked){atualizarMenu.modo=modo.value;atualizarMenu.erro='';anuRender();anuRefocus(`[data-atualizar-modo][value="${anuSel(modo.value)}"]`);}return;}
 const conta=e.target.closest('[data-atualizar-conta]');
 if(conta){if(atualizarMenu){const id=conta.dataset.atualizarConta;if(conta.checked)atualizarMenu.marcadas.add(id);else atualizarMenu.marcadas.delete(id);atualizarMenu.erro='';anuRender();anuRefocus(anuOpt('data-atualizar-conta',id));}return;}
 const item=e.target.closest('[data-lst-vinc-item]');
 if(item&&anuPop?.tipo==='vincular'){
  const pop=anuPop,row=anuPopRow(),id=item.dataset.lstVincItem,chosen=(pop.itens||[]).find(i=>String(i.id)===id)||{id,sku:row.produto_sku,nome:row.produto_nome};
  anuPopClose({focus:true,save:false});
  if(item.checked)anuLink(row,chosen,{focus:true});else anuUnlink(row,{focus:true});
  return;
 }
 const on=e.target.closest('[data-lst-virtual-on]');
 if(on&&anuPop?.tipo==='virtual'){const pop=anuPop;pop.ligado=on.checked;pop.editado=true;pop.erro='';anuVirtualPaint(pop);if(pop.ligado){const n=document.querySelector('[data-lst-virtual-n]');if(n){n.focus();n.select?.();}}return;}
});
let anuTyping=0;
document.addEventListener('input',e=>{
 const t=e.target;if(!t?.matches)return;
 if(t.matches('form[data-lst-bar] [name=query]')){
  clearTimeout(anuTyping);const value=t.value,tab=lstT();
  anuTyping=setTimeout(()=>{if(tab.query()!==value)tab.search(value);},250);return;
 }
 if(t.matches('[data-lst-contas-q]')){anuContaBusca=t.value;anuRender();return;}
 // O número do "Um anúncio": só o botão muda (sem redesenhar o menu a cada letra).
 if(t.matches('[data-atualizar-numero]')&&atualizarMenu){
  atualizarMenu.numero=t.value;const errou=!!atualizarMenu.erro;atualizarMenu.erro='';
  if(errou){anuRender();return;}
  const go=document.querySelector(`[data-atualizar-go="${anuSel(t.dataset.atualizarNumero)}"]`),d=atualizarMenu.contas;
  if(go)go.disabled=!(t.value.trim()&&!atualizarMenu.carregando&&!atualizarMenu.enviando&&d?.pode_atualizar);
  return;
 }
 if(t.matches('[data-lst-cod-q]')&&anuCodigos[t.dataset.lstCodQ]){
  const key=t.dataset.lstCodQ,c=anuCodigos[key];c.busca=t.value;
  if(c.teto){c.teto=false;anuCodPaint(key);}
  clearTimeout(c.timer);c.timer=setTimeout(()=>anuCodLer(key),250);return;
 }
 if(t.matches('[data-lst-vinc-q]')&&anuPop?.tipo==='vincular'){
  const pop=anuPop;pop.q=t.value;pop.editado=true;clearTimeout(anuPopTyping);
  if(pop.enterErro){pop.enterErro='';anuVincularPaint(pop);}
  anuPopTyping=setTimeout(()=>anuVincularSearch(pop,pop.q,false),250);return;
 }
 if(t.matches('[data-lst-virtual-n]')&&anuPop?.tipo==='virtual'){const pop=anuPop;pop.numero=t.value;pop.editado=true;pop.erro='';anuVirtualPaint(pop);}
});
document.addEventListener('submit',e=>{
 if(!e.target.matches?.('form[data-lst-bar]'))return;
 e.preventDefault();clearTimeout(anuTyping);
 const value=e.target.querySelector('[name=query]')?.value??'',tab=lstT();
 if(tab.query()!==value)tab.search(value);
});
document.addEventListener('keydown',e=>{
 if(page!=='products'||editingProduct||!lstNaAba())return;
 if(e.key==='Escape'){
  if(anuPop){anuPopClose({focus:true});return;}
  if(anuMenu){const key=anuMenu;anuMenuClose();anuRefocus(anuOpt('data-lst-menu',key));return;}
  if(atualizarAberto){const escopo=atualizarAberto;atualizarFechar();anuRefocus(anuOpt('data-atualizar-menu',escopo));}
  return;
 }
 if(e.key!=='Enter')return;
 if(e.target.closest?.('[data-lst-pop="virtual"]')&&anuPop?.tipo==='virtual'){e.preventDefault();anuVirtualSave(anuPop,{enter:true});return;}
 if(e.target.matches?.('[data-lst-vinc-q]')&&anuPop?.tipo==='vincular'){e.preventDefault();if(!e.isComposing&&e.keyCode!==229)anuVincularEnter(anuPop,e.target.value);return;}
 if(e.target.matches?.('[data-atualizar-numero]')){e.preventDefault();if(!e.isComposing&&e.keyCode!==229)atualizarIr(e.target.dataset.atualizarNumero);return;}
 if(e.target.matches?.('[data-lst-vinc-q],[data-lst-contas-q],[data-lst-cod-q]'))e.preventDefault();
});
// Rolar a lista (ou a página) fecha o menu da linha; rolar dentro do próprio menu, não. Logo depois de
// um desenho o navegador pode acertar a rolagem sozinho: isso não conta.
const lstFrameLeft={};
document.addEventListener('scroll',e=>{
 const t=e.target;
 if(t&&t.nodeType===1&&t.matches('[data-lst-frame]'))lstFrameLeft[productsView]=t.scrollLeft;
 if(!anuPop)return;
 if(t&&t.nodeType===1&&t.closest('[data-lst-pop]'))return;
 if(performance.now()-anuRenderedAt<150)return;
 anuPopClose();
},true);
