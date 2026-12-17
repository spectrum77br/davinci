'use strict';
// M-354 (03/12/2026): a função ÚNICA que junta os códigos pelo número do produto (o código sem a tag de
// envio de cada peça; não é a coluna "Número" da lista). Sem tela, sem rede e sem gravar: a lista, o
// resumo do estoque, o cadastro do produto e a aba Anúncios usam esta e não criam outra.
//  produtosPorNumero() → {tags, grupos, porCodigo}: uma passada só, guardada até mudarem os produtos (o
//   state), as categorias ou as tags. `grupos` na ordem da lista; `porCodigo` acha o grupo pelo código em
//   minúsculas (Map). Grupo = {numero, kit, codigos, tags}: todos os códigos não excluídos e, por tag
//   ('.sp'), o que aparece nela. Código = {sku, ativo, tag, escrita, misto, fim, produto}.
//  numeroSaldos(grupo) → {tags, total}: Estoque, Reservado e Disponível de cada tag e do Total, lidos na
//   hora (o saldo que muda ao vivo e o produto relido pelo cadastro já valem, sem agrupar de novo).
//  numeroKitSaldos(grupo) → {tags, total}: do kit, quantos as peças de cada armazém montam (12/12/2026, abaixo).
//  numeroKitPeca(peça, tag) → o código da peça do kit naquele armazém (o "Abrir componente" do quadro do kit).
//  numeroDoCodigo('dg054.ci+a003.ci') → 'dg054+a003': a mesma regra do servidor (erp_local/numero.py);
//   os mesmos casos nos dois testes (erp_local_tests/numero_casos.json).
// Mala e eletro sem tag no código contam aqui (se esta tag está em Cadastros › Tag de envio).
const NUMERO_TAG_PADRAO='.cd';
// As tags que Cadastros › Tag de envio respondeu, A–Z e em minúsculas; sem resposta, nenhuma (nunca as
// iniciais do catalogListDefaults).
function numeroTags(lista=catalogLists?catalogListOf('tags_envio'):[]){return [...new Set(lista.map(t=>String(t).trim().toLowerCase()))].filter(t=>t&&!t.includes('+'));}
// 11/12/2026: o produto do catálogo de quem não é administrador (nivel.js, erpCatalogo) já traz o nome da categoria.
const numeroCategoria=p=>String((p.category_name!==undefined?p.category_name:catalogCategoryNamesOf().get(p.category?.id))||'').trim();
// O que o código diz, peça por peça ("+" separa):
//  numero: sem a tag de cada peça (só sai tag do cadastro: b025.12, z2817.mala e z2827.us ficam inteiros);
//  tag: a que TODAS as peças têm (`escrita`); sem tag nenhuma, a do campo Tag de envio do cadastro (M-463:
//   `gravadas`, {'z0218':'.dv'}; nunca no kit com "+") ou a padrão da mala e do eletro;
//  misto: tags diferentes, ou só parte das peças com tag — fica sem tag, só no Total;
//  fim: o fim fora do cadastro (ponto e duas letras, como .us), que sem o campo também deixa o código só no Total.
// Os mesmos casos da Movimentação, no servidor: erp_local_tests/tag_envio_casos.json.
function numeroLer(sku,categoria='',tags=numeroTags(),gravadas=catalogLists?.tags_produtos){
 const pecas=String(sku??'').toLowerCase().split('+').map(t=>{const peca=t.trim(),tag=p2TagOf(peca,tags);return {numero:peca.slice(0,peca.length-tag.length),tag,fim:tag?'':peca.match(/.(\.[a-z]{2})$/)?.[1]||''};});
 const comum=k=>pecas.every(p=>p[k]===pecas[0][k])?pecas[0][k]:'';
 const tag=comum('tag'),misto=!tag&&pecas.some(p=>p.tag),campo=!tag&&pecas.length===1&&tags.find(t=>t===gravadas?.[pecas[0].numero])||'';
 const padrao=!tag&&!misto&&!pecas.some(p=>p.fim)&&/^(mala|eletro)/i.test(categoria)&&tags.includes(NUMERO_TAG_PADRAO);
 return {numero:pecas.map(p=>p.numero).join('+'),tag:tag||campo||(padrao?NUMERO_TAG_PADRAO:''),escrita:!!tag,misto,fim:misto||campo?'':comum('fim')};
}
// M-463: a tag do campo Tag de envio, só no código que não termina em tag.
function numeroTagGravada(sku){const c=numeroLer(sku);return c.escrita?'':c.tag;}
const numeroDoCodigo=(sku,tags=numeroTags())=>numeroLer(sku,'',tags).numero;
// M-363: o mesmo número com as letras como o código escreve (zABS-01.sp → zABS-01), para a tela.
const numeroEscrito=(sku,tags=numeroTags())=>String(sku??'').split('+').map(t=>{const peca=t.trim();return peca.slice(0,peca.length-p2TagOf(peca,tags).length);}).join('+');
// A Tag de envio que o resumo do estoque diz de um código, mesmo se outro código ocupa a tag no número.
function numeroTagDoProduto(p){const c=numeroLer(p.sku,numeroCategoria(p));return c.tag||c.fim||'—';}
// Dois códigos na mesma tag: fica o que a traz escrita, depois o ativo, depois o 1º da lista; o outro
// conta só no Total. O kit nunca entra no grupo do produto simples, mesmo com o mesmo número.
function numeroAgrupar(produtos,tags=numeroTags(),categoriaDe=numeroCategoria){
 const grupos=new Map(),porCodigo=new Map(),lugar=new Map(produtos.map((p,i)=>[p,i])),peso=c=>c.escrita*2+c.ativo;
 for(const p of sortCatalog(produtos)){
  const status=productStatusOf(p);if(status==='deleted')continue;
  const {numero,...lido}=numeroLer(p.sku,categoriaDe(p),tags),kit=hasComposition(p),chave=`${kit}|${numero}`,i=lugar.get(p);
  const c={sku:p.sku,ativo:status==='active',...lido,get produto(){return produtos[i];}};
  let g=grupos.get(chave);if(!g)grupos.set(chave,g={numero,kit,codigos:[],tags:{}});
  g.codigos.push(c);porCodigo.set(String(p.sku).trim().toLowerCase(),g);
  if(c.tag&&(!g.tags[c.tag]||peso(c)>peso(g.tags[c.tag])))g.tags[c.tag]=c;
 }
 return {tags,grupos:[...grupos.values()],porCodigo};
}
// 10/12/2026, Marco: "produto simples que não tem ele não pode mostrar traço e sim zero" — o simples sem
// registro num armazém mostra 0 nele (lista, Excel e aba Envio); o serviço segue "—" e o composto, na lista e no
// Excel, o número das peças naquele armazém ou "—" (Eduardo, 12/12/2026: numeroKitSaldos, abaixo; a aba Envio do
// cadastro do kit segue com o saldo do servidor).
const numeroZeraSemArmazem=grupo=>!!grupo&&!grupo.kit&&grupo.codigos.some(c=>c.produto.kind!=='service');
const NUMERO_SALDO_ZERO=Object.freeze({estoque:0,reservado:0,disponivel:0});
// M-742 (10/12/2026): o armazém que o produto Simples ainda não abriu. O Estoque abre o armazém na 1ª Entrada
// (ou no Transferir) nele: aqui sai o código desse lançamento (dg200 + .ci = dg200.ci) ou '' quando não há o que
// abrir — a tag já tem código, composto ou serviço, nenhum código ativo, a mala e o eletro (moram no geral, no
// .cd, como o código z da Devolução) ou o Estoque ainda na ponte do Bling. O armazém excluído conta como não
// aberto (o código excluído não entra no grupo). O servidor confere tudo de novo (erp_local/produto_novo.py).
// M-1024 (17/12/2026): com `transferir`, a mala, o eletro e o z também abrem (o Transferir: z2845 → z2845.sp),
// menos na tag do geral (numeroGeral: ela é o próprio código sem tag). A Entrada segue sem a opção.
const numeroSemArmazem=p=>/^(mala|eletro)/i.test(numeroCategoria(p))||/^z\d{4,}$/i.test(numeroDoCodigo(p.sku));
function numeroAbreArmazem(grupo,tag,{transferir=false}={}){
 if(!grupo||grupo.kit||!tag||grupo.tags[tag]||typeof estoqueProprio!=='function'||!estoqueProprio())return '';
 const simples=grupo.codigos.filter(c=>c.produto.kind==='simple'&&!hasComposition(c.produto));
 if(!simples.length||simples.length!==grupo.codigos.length||!simples.some(c=>c.ativo))return '';
 if(simples.some(c=>c.misto||c.fim||(!transferir&&numeroSemArmazem(c.produto))))return '';
 if(transferir&&tag===numeroGeral(grupo)?.tag)return '';
 return numeroEscrito(simples[0].sku)+tag;
}
// M-1023/M-1024 (17/12/2026): o geral da mala, do eletro e do z — o código sem tag escrita (z2845), que mora no
// "geral" mesmo depois de abrir outro armazém pelo Transferir — e a tag em que a tela o mostra (c.tag: a do campo
// Tag de envio, senão a .cd; a mesma do servidor, produto_novo.tag_do_geral). null quando o número não tem esse
// código, ou quando outro código traz a tag escrita (z0218.dv ganha do z0218, M-463).
function numeroGeral(grupo){
 if(!grupo||grupo.kit)return null;
 const c=grupo.codigos.find(c=>!c.escrita&&!c.misto&&!c.fim&&c.produto.kind==='simple'&&!hasComposition(c.produto)&&numeroSemArmazem(c.produto));
 if(!c)return null;
 const tag=c.tag||NUMERO_TAG_PADRAO,dono=grupo.tags[tag];
 return dono&&dono!==c?null:{sku:c.sku,tag};
}
let numeroGuardado=null,numeroGuardadoDe=[];
function produtosPorNumero(){
 const produtos=erpProdutos(),de=[produtos,state?.categories,catalogLists];
 if(!numeroGuardado||de.some((v,i)=>v!==numeroGuardadoDe[i])){numeroGuardadoDe=de;numeroGuardado=numeroAgrupar(produtos);}
 return numeroGuardado;
}
// O saldo de um código pelos depósitos do total (os da coluna Estoque, productAvailable); null = "—"
// (desconhecido ou serviço). Kit: o saldo pronto do servidor (a peça com menos), sem reserva própria.
function numeroSaldo(p){
 const disponivel=productAvailable(p),conta=(p.balances||[]).filter(b=>b.in_total!==false);
 if(p.kind==='kit')return {estoque:disponivel,reservado:disponivel===null?null:0,disponivel};
 return {estoque:sideSum(conta,'physical'),reservado:sideSum(conta,'reserved'),disponivel};
}
// Um saldo desconhecido deixa a soma "—"; o serviço não tem estoque e fica fora dela. `saldoDe`: outro
// jeito de ler o saldo de um produto (ex.: com o lançamento recente da tela, stockShownAvailable).
function numeroSaldos(grupo,saldoDe=numeroSaldo){
 const tags={},soma=[];
 for(const c of grupo.codigos){
  const p=c.produto,saldo=saldoDe(p);
  if(grupo.tags[c.tag]===c)tags[c.tag]=saldo;
  if(p.kind!=='service')soma.push(saldo);
 }
 return {tags,total:{estoque:sideSum(soma,'estoque'),reservado:sideSum(soma,'reservado'),disponivel:sideSum(soma,'disponivel')}};
}
// 12/12/2026, Eduardo: o kit (Composto) mostra, em cada armazém, quantos kits dá para montar com as peças DAQUELE
// armazém — o menor, entre as peças, de (disponível da peça no armazém ÷ quantidade dela no kit), para baixo. O
// disponível da peça é o número que a lista mostra para o produto simples naquele armazém (o código do número da
// peça na tag). Peça sem registro no armazém, desconhecida, com 0 ou negativa (não dá 1 kit): "—" nesse armazém;
// nunca 0. O Total é a soma dos armazéns que deram número ("—" se nenhum deu). O kit continua sem saldo e sem baixa
// próprios: este número é só o que a lista e o Excel mostram e nunca entra em soma de outra coisa (o saldo das tags
// no Layout e o Total do simples seguem sem o kit). Só o kit virtual (kind 'kit'); o produto com estrutura física
// segue "—".
//  numeroKitSaldos(grupo, disponivelDe) → {tags: {'.pi': 85, '.sp': 2}, total: 87 | null}; `disponivelDe(p)`: o
//   disponível de um código (a lista: stockShownAvailable, com o lançamento recente; o Excel: productAvailable).
//  numeroKitPecas(grupo, tags) → [{numero, quantidade}] (a mesma peça repetida soma) ou null (sem peças, quantidade ruim).
// O produto simples pelo número da peça: um Map por agrupamento (nunca um find por célula).
const numeroSimplesGuardado=new WeakMap();
function numeroSimplesPorNumero(n=produtosPorNumero()){
 let m=numeroSimplesGuardado.get(n);
 if(!m){m=new Map(n.grupos.filter(g=>!g.kit).map(g=>[g.numero,g]));numeroSimplesGuardado.set(n,m);}
 return m;
}
function numeroKitPecas(grupo,tags=numeroTags()){
 if(!grupo?.kit)return null;
 const kits=grupo.codigos.filter(c=>c.produto.kind==='kit'),c=kits.find(c=>c.ativo)||kits[0];if(!c)return null;
 const p=c.produto,s=p.structure,lista=s?.expanded?.length?s.expanded:s?.components?.length?s.components:p.components||[];
 const pecas=new Map();
 for(const x of lista){
  const numero=numeroDoCodigo(x?.sku,tags),q=Number(x?.quantity);
  if(!numero||!Number.isFinite(q)||q<=0)return null;
  pecas.set(numero,(pecas.get(numero)||0)+q);
 }
 return pecas.size?[...pecas].map(([numero,quantidade])=>({numero,quantidade})):null;
}
function numeroKitSaldos(grupo,disponivelDe=productAvailable,n=produtosPorNumero()){
 const tags={},pecas=numeroKitPecas(grupo,n.tags);let total=null;
 if(!pecas)return {tags,total};
 const simples=numeroSimplesPorNumero(n);
 for(const t of n.tags){
  let menor=Infinity;
  for(const {numero,quantidade} of pecas){
   const c=simples.get(numero)?.tags[t],d=c?disponivelDe(c.produto):null,v=d===null||d===undefined?NaN:Number(d);
   // 1e-9: 3 ÷ 0,1 dá 29,999… em ponto flutuante.
   menor=Number.isFinite(v)?Math.min(menor,Math.floor(v/quantidade+1e-9)):-Infinity;
   if(menor<1)break;
  }
  if(menor>=1&&Number.isFinite(menor)){tags[t]=menor;total=(total??0)+menor;}
 }
 return {tags,total};
}
// Os três números do Excel no formato do numeroSaldo (kit: Estoque = Disponível, Reservado 0; "—" = fora).
const numeroKitTres=v=>({estoque:v,reservado:0,disponivel:v});
// A peça do kit num armazém, para o "Abrir componente" do quadro do kit (product-stock.js): a peça sem a tag no código
// ('dg018') é o código do número dela naquela tag (dg018.pi), o mesmo que deu o número do kit (numeroKitSaldos); sem
// código lá, a própria peça. A peça com a tag escrita (dg018.pi) e o quadro sem tag ficam com a peça como está.
//  numeroKitPeca('dg018', '.pi') → {sku: 'dg018.pi', esperado: 'dg018.pi'}; sem o dg018.pi: {sku: 'dg018', esperado:
//   'dg018.pi'} (`esperado`: o código que o quadro diz que falta, quando nem ele nem a peça estão no cadastro).
function numeroKitPeca(sku,tag,n=produtosPorNumero()){
 const lido=numeroLer(sku,'',n.tags);
 if(!tag||lido.escrita)return {sku,esperado:sku};
 const c=numeroSimplesPorNumero(n).get(lido.numero)?.tags[tag];
 return c?{sku:c.sku,esperado:c.sku}:{sku,esperado:numeroEscrito(sku,n.tags)+tag};
}
