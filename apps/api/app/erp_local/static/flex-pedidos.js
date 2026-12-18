'use strict';
// Pedidos 2 › "Pedidos Flex" (02/12/2026; nasceu em Produtos › Anúncios e no mesmo dia foi para o Pedidos 2,
// pedido do dono: pedidos2.js, pvNoFlex; a aba saiu da tela em 03/12/2026 e a vista ficou sem entrada): a vista Pedidos Flex da Logística (pages/logistica.vue,
// aba Flex) no padrão desta tela. Lê as MESMAS rotas do DaVinci com o login da pessoa:
//   GET  /api/logistica?envio=flex                        os casos Flex (o que a Logística lista)
//   GET  /api/flex/pedidos?so_alerta=true&abertos=true    os pedidos Flex sem peça no local de saída
//   GET  /api/flex/anuncios?limit=1                       quantos anúncios esperam aprovação (a outra vista)
//   POST /api/logistica/{id}/atualizar-meli | -shopee     "Atualizar status" de UM pedido
//   POST /api/flex/pedidos/{bling_id}/acertado            "Estoque acertado" (pede confirmação)
//
// O que tem aqui, ponto a ponto:
//   barra     busca (pedido, produto, SKU, conta, rastreio, cliente…), Plataforma, Conta, Mostrar (A
//             acompanhar / Tudo), Situação, Data (De/Até), limpar, Atualizar, "N de M pedidos"
//   aviso     "N pedido(s) Flex sem peça em <cidade>" (leva ao quadro, embaixo da lista)
//   cartões   A acompanhar (ou Pedidos) · Sem regra (decidir) · Monitorar · Problemas · Com chamado
//   etiquetas a situação dos casos, com a contagem (clicar filtra)
//   lista     Data, Pedido (M-1052: símbolo da loja + nº na plataforma, com copiar), Conta (+ "sem peça em <cidade>"), Cliente, SKU, Produto,
//             Status (com copiar a chave, atualizar e "desde quando"), Situação, Transportadora (o que o
//             TRACKen diz, CEP divergente, rastreio com copiar, pacote de volta), Chamado, Regra
//   direita   Onde agir hoje · Raio-X do pedido clicado (produtos, status campo a campo, envio, situação e
//             regra, transportadora com o histórico, chamado)
//   embaixo   o quadro "Pedidos Flex sem peça em <cidade>", com "Estoque acertado"
//
// AS AÇÕES (o motor do "Atualizar", a consulta da transportadora, "Não conseguiu entregar", aplicar a
// situação e a mensagem pela regra, Threema, chamado ao ML, editar o caso e o Excel) estão em
// flex-pedidos-acoes.js. Só a Logística tem "novo caso" e "Informar", que não são do Flex.

// A lista se relê sozinha de 30 em 30 s (o AUTO_REFRESH_MS da Logística).
const FP_POR_PAGINA=50,FP_PARADO_DIAS=3,FP_RELER_MS=30000;
const FP_FILTRO_PADRAO={plataforma:'',conta:'',mostrar:'acompanhar',situacao:'',de:'',ate:'',busca:''};
let fpRows=[],fpLido=false,fpPedida=false,fpLoading=false,fpErro='',fpSeq=0,fpTimer=null,fpBuscaTimer=null;
let fpF={...FP_FILTRO_PADRAO},fpBusca='',fpCartao='all',fpMenu='',fpPagina=1,fpRaio='';
let fpSemPeca=[],fpAlertas={},fpAguardando=null,fpAtualizando=new Set(),fpAcertando=new Set();
const fpNorm=s=>String(s||'').trim().toLowerCase();
const fpEhMl=c=>fpNorm(c.plataforma).includes('mercado');
const fpEhShopee=c=>fpNorm(c.plataforma).includes('shopee');
// M-1051: o pedido como a pessoa o conhece, pelo nº NA PLATAFORMA. Onde cabe desenho, o símbolo da loja + o nº;
// em texto puro, o nome + o nº ("Shopee 261129H3YNSY25"); sem o nº da plataforma, o nº de hoje, sem palavra nenhuma.
// O canal só sai do Mercado Livre e da Shopee (as do Flex): storeMark('') desenharia o carrinho.
const fpCanal=c=>{const p=fpNorm(c.plataforma);return ['mercado livre','mercadolivre','ml'].includes(p)||p.includes('mercado')?'ml':p.includes('shopee')?'shopee':'';};
const fpMarca=c=>fpCanal(c)?storeMark(fpCanal(c)):'';
const fpNumero=c=>c.pedido_marketplace?(fpCanal(c)?`${fxPlataforma(fpCanal(c))} ${c.pedido_marketplace}`:String(c.pedido_marketplace)):String(c.pedido_bling||'—');
const fpNumeroHtml=c=>c.pedido_marketplace?`${fpMarca(c)}<span class="pv-mono">${esc(c.pedido_marketplace)}</span>`:esc(c.pedido_bling||'—');
const fpChave=c=>String(c.status_plataforma||'');
// Sem ticket na aba Chamados, vale o protocolo anotado na linha.
const fpChamadoAberto=c=>c.chamado_aba?!c.chamado_aba.resolvido:!!String(c.chamado||'').trim();
const fpSituacaoChamado=c=>fpChamadoAberto(c)?'Aberto':c.chamado_aba?.resolvido?'Encerrado':null;
// "Problemas" e nenhum chamado aberto: ninguém está olhando.
const fpProblemaSemChamado=c=>fpNorm(c.status_bling)==='problemas'&&!fpChamadoAberto(c);
// Vermelho: tem status na plataforma, mas nenhuma regra da aba Status casa e não chegou ao fim.
const fpPrecisaAtencao=c=>!!fpNorm(fpChave(c))&&!c.acao_match&&!c.acao_resolvido;
// "A acompanhar" esconde o que chegou ao fim sem pedir monitoramento, menos o Problemas sem chamado.
const fpEscondido=c=>!!c.acao_resolvido&&!c.acao_monitorar&&!fpProblemaSemChamado(c);
const fpCorreios=r=>{const t=String(r||'').trim().toUpperCase();return t.length>=4&&t.endsWith('BR');};
const fpLeituraVelha=c=>{const d=fxData(c.localizacao_at);return !!d&&(Date.now()-d.getTime())/86400000>FP_PARADO_DIAS;};
const fpAlerta=c=>(c.pedido_bling&&fpAlertas[c.pedido_bling])||null;
// De onde sai o pedido do aviso (M-373: com a tag por conta valendo, a cidade vem nele).
const fpCidade=c=>fpSemPeca.find(p=>String(p.numero)===String(c.pedido_bling))?.cidade||fxCidade();
function fpNoCartao(c,k){
 switch(k){
  case 'sem_regra':return fpPrecisaAtencao(c);
  case 'monitorar':return !!c.acao_monitorar;
  case 'problemas':return fpNorm(c.status_bling)==='problemas';
  case 'chamado':return !!(c.chamado||c.chamado_aba);
  case 'divergencia':return !!c.divergencia;
  case 'correios_parado':return fpCorreios(c.rastreio)&&!c.entregue_em&&fpLeituraVelha(c);
  case 'problemas_sem_chamado':return fpProblemaSemChamado(c);
  default:return true;
 }
}
// A base (sem o cartão e sem a situação); cartões contam sem o cartão, etiquetas contam sem a situação.
function fpBase(){
 const q=fpF.busca.toLowerCase(),tudo=fpF.mostrar==='tudo';
 return fpRows.filter(c=>{
  if(!tudo&&fpEscondido(c))return false;
  if(fpF.plataforma==='ml'&&!fpEhMl(c))return false;
  if(fpF.plataforma==='shopee'&&!fpEhShopee(c))return false;
  if(fpF.conta&&(c.conta||'')!==fpF.conta)return false;
  if(fpF.de&&(!c.data||c.data<fpF.de))return false;
  if(fpF.ate&&(!c.data||c.data>fpF.ate))return false;
  if(q){
   const hay=[c.pedido_bling,c.pedido_marketplace,c.conta,c.rastreio,c.chamado,c.localizacao,c.volta_rastreio,c.volta_localizacao,c.divergencia,c.status_bling,c.status_plataforma,c.cliente_nome,c.servico_envio,...(c.produtos||[]).flatMap(p=>[p.nome,p.sku])].filter(Boolean).join(' ').toLowerCase();
   if(!hay.includes(q))return false;
  }
  return true;
 });
}
const fpNaSituacao=c=>!fpF.situacao||(c.status_bling||'')===(fpF.situacao==='(sem)'?'':fpF.situacao);
const fpFiltradas=()=>fpBase().filter(c=>fpNaSituacao(c)&&fpNoCartao(c,fpCartao));
const fpFiltrosAtivos=()=>!!(fpF.plataforma||fpF.conta||fpF.situacao||fpF.de||fpF.ate||fpBusca.trim())||fpF.mostrar!=='acompanhar'||fpCartao!=='all';
// Quantos pedidos a vista mostra de fábrica (a contagem ao lado de "Pedidos Flex"): os a acompanhar.
function flexPedidosContagem(){return fpLido?fpRows.filter(c=>!fpEscondido(c)).length:null;}

async function fpCarregar(){
 const meu=++fpSeq;fpLoading=true;if(flexOnTab())fxRender();
 try{
  const r=await fxApi('/api/logistica?envio=flex');
  if(meu!==fpSeq)return;
  fpRows=Array.isArray(r)?r:[];fpErro='';fpLido=true;
  if(fpRaio&&!fpRows.some(c=>c.id===fpRaio))fpRaio='';
 }catch(e){if(meu===fpSeq)fpErro=fxErroTexto(e);}
 finally{if(meu===fpSeq){fpLoading=false;if(flexOnTab())fxRender();else if(typeof pvFlexChegou==='function')pvFlexChegou();}}
}
// Informativo: sem os avisos a tela continua funcionando.
async function fpCarregarAvisos(){
 try{
  const [pedidos,anuncios]=await Promise.all([fxApi('/api/flex/pedidos?so_alerta=true&abertos=true'),fxApi('/api/flex/anuncios?limit=1').catch(()=>null)]);
  const mapa={},lote=fxLoteLocal();
  for(const p of Array.isArray(pedidos)?pedidos:[]){
   if(!p.numero)continue;
   if(p.acerto_pendente)mapa[p.numero]=`Saiu pelo Flex sem passar pelo .${p.lote||lote}: o estoque baixou outro lote. Acerte o estoque (transferência para o .${p.lote||lote}) e marque "Estoque acertado" no quadro Pedidos Flex sem peça, embaixo da lista.`;
   else if(p.alerta)mapa[p.numero]=p.alerta;
  }
  fpAlertas=mapa;fpSemPeca=Array.isArray(pedidos)?pedidos:[];
  if(anuncios?.resumo)fpAguardando=Number(anuncios.resumo.aguardando)||0;
 }catch(_){return;}
 if(flexOnTab())fxRender();
}
const fpCarregarTudo=()=>Promise.all([fpCarregar(),fpCarregarAvisos()]);
function fpEnsure(){
 if(!fpPedida){fpPedida=true;fpCarregarTudo();}
 if(!fpTimer)fpTimer=setInterval(()=>{
  if(!flexOnTab()||flexSubDe()!=='pedidos'){clearInterval(fpTimer);fpTimer=null;return;}
  if(typeof document!=='undefined'&&document.visibilityState&&document.visibilityState!=='visible')return;
  if(fpLoading||fpAtualizando.size||fpAcertando.size||fpFazendo.size||fpMotor||fpMenu||document.querySelector('#fx-confirma,#fp-nao-entregue,#fp-editar'))return;
  fpCarregarTudo();
 },FP_RELER_MS);
}

// ─── Textos das células ──────────────────────────────────────────────────────────────────────────
const FP_SITUACAO_COR={problemas:'vermelho',entregue:'verde',atendido:'cinza','em andamento':'azul','aguardando devolução':'ambar','aguardando cancelamento':'ambar','manutenção':'violeta','em aberto':'ceu'};
const fpSituacaoCor=s=>FP_SITUACAO_COR[fpNorm(s)]||'cinza';
const fpDia=iso=>{const m=/^(\d{4})-(\d{2})-(\d{2})/.exec(String(iso||''));return m?`${m[3]}/${m[2]}/${m[1]}`:'';};
// "desde ~02/12 08:17 · há 13 min": quando o status MUDOU (não a última leitura).
function fpStatusDesde(c){
 const linhas=(c.status_detalhe||[]).filter(l=>l.em&&fxData(l.em));if(!linhas.length)return '';
 const top=linhas.reduce((a,b)=>fxData(b.em).getTime()>fxData(a.em).getTime()?b:a),d=fxData(top.em);
 const quando=d.toLocaleString('pt-BR',{day:'2-digit',month:'2-digit',...(d.getFullYear()===new Date().getFullYear()?{}:{year:'numeric'}),hour:'2-digit',minute:'2-digit'}).replace(',','');
 return `desde ${top.fonte&&top.fonte!=='plataforma'?'~':''}${quando} · ${fxDesde(top.em)}`;
}
// O status aberto campo a campo, do mais antigo para o mais novo (sem data vai para o fim).
const fpStatusLinhas=c=>(c.status_detalhe||[]).map((l,i)=>[l,i]).sort((a,b)=>(a[0].em?0:1)-(b[0].em?0:1)||String(a[0].em||'').localeCompare(String(b[0].em||''))||a[1]-b[1]).map(([l])=>({quando:l.em?fxDataHora(l.em).replace(',',''):'',aprox:!!(l.em&&l.fonte&&l.fonte!=='plataforma'),rotulo:l.campo==='return_destino'?'Destino da devolução':l.rotulo,valor:l.campo==='return_destino'?({seller_address:'endereço da conta',warehouse:'galpão do ML'})[l.valor]||l.valor:l.valor}));
const fpProdutoTitulo=c=>(c.produtos||[]).map(p=>`${p.nome||'—'}${p.quantidade&&p.quantidade>1?` ×${p.quantidade}`:''}${p.sku?` (${p.sku})`:''}`).join('\n');
function fpTrackenTitulo(c){
 const t=c.tracken;
 if(!t)return 'Ainda não consultado na transportadora (a aba Flex consulta ao abrir e de 30 em 30 min)';
 if(!t.achado)return `${t.erro||'A transportadora ainda não tem este pedido'}${t.lido_em?` — conferido ${fxDataHora(t.lido_em)}`:''}`;
 return [`Remessa ${t.remessa||'—'} · ${t.status||''}`,...(t.historico||[]).map(e=>`${e.em?fxDataHora(e.em):'—'} · ${e.descricao||''}${e.observacao?` (${e.observacao})`:''}`),t.lido_em?`conferido ${fxDataHora(t.lido_em)}`:''].filter(Boolean).join('\n');
}
const fpCepAviso=c=>{const d=c.cep_divergente;return d?.bling&&d?.entrega?`CEP do pedido diferente do da entrega (pedido ${d.bling} · entrega ${d.entrega})`:'';};
const fpCepTitulo=c=>{const d=c.cep_divergente;if(!d?.bling||!d?.entrega)return '';const base='O cliente mudou o endereço na loja depois da compra: a etiqueta (e a transportadora) tem o CEP da entrega; o pedido ficou com o antigo.';return d.nf_segura?`${base} A NF automática do DaVinci segura este pedido até o endereço ser corrigido.`:base;};
const fpVoltaTitulo=c=>[c.volta_rastreio,c.volta_localizacao].filter(Boolean).join(' — ')+(c.volta_localizacao_em?` (${fxDataHora(c.volta_localizacao_em)})`:'');
const fpPodeAtualizar=c=>fxPodeAgir()&&!!c.pedido_marketplace&&(fpEhMl(c)||fpEhShopee(c));

// ─── Ações ───────────────────────────────────────────────────────────────────────────────────────
const FP_ERRO_ATUALIZAR={sem_pedido:'O pedido não tem o número da plataforma.',sem_integracao:'Não achei a conta deste pedido nas integrações.',sem_acesso:'Não deu para acessar a conta na plataforma (reconecte em Integrações).',nao_encontrado:'A plataforma não achou este pedido.'};
async function fpAtualizarStatus(id){
 const c=fpRows.find(x=>x.id===id);if(!c||!fpPodeAtualizar(c)||fpAtualizando.has(id))return;
 fpAtualizando.add(id);fxRender();
 try{
  const antes=fpChave(c),novo=await fxApi(`/api/logistica/${encodeURIComponent(id)}/atualizar-${fpEhMl(c)?'meli':'shopee'}`,{method:'POST'});
  // A resposta dessa rota não traz o que a transportadora disse: fica o que a lista já tinha.
  if(novo&&typeof novo==='object'){const i=fpRows.findIndex(x=>x.id===id);if(i>=0)fpRows.splice(i,1,{...novo,tracken:novo.tracken??c.tracken,cep_divergente:novo.cep_divergente??c.cep_divergente,cliente_nome:novo.cliente_nome??c.cliente_nome});}
  const depois=fpChave(novo||c);
  fxAviso(depois!==antes?'Status atualizado':'Status conferido',depois!==antes?`${antes||'—'} → ${depois||'—'}`:`Continua: ${depois||'—'}`);
 }catch(e){fxAviso('Não foi possível atualizar o status',fxErroTexto(e,FP_ERRO_ATUALIZAR),true);}
 finally{fpAtualizando.delete(id);if(flexOnTab())fxRender();}
}
// M-1052: o pedido sem peça pelo nº na plataforma (numeroloja), com o nome da loja; sem ele, o nº de hoje.
// O bling_id é só a chave das rotas: nunca aparece.
const fpSemPecaNum=p=>String(p.numeroloja||p.numero||'');
const fpSemPecaNumero=p=>p.numeroloja?`${p.plataforma?`${fxPlataforma(p.plataforma)} `:''}${p.numeroloja}`:String(p.numero||'—');
async function fpMarcarAcertado(blingId){
 const p=fpSemPeca.find(x=>String(x.bling_id)===String(blingId));if(!p||!fxPodeAgir()||fpAcertando.has(p.bling_id))return;
 const lote=p.lote||fxLoteLocal();
 const ok=await fxConfirmar(`Pedido ${fpSemPecaNumero(p)}: o estoque já foi acertado?`,[`Ele saiu pelo Flex (estoque .${lote}), mas o estoque baixou outro lote.`,`Confirme só depois de transferir a peça para o .${lote} — até lá o sistema desconta o pedido das peças livres de lá.`],'Estoque acertado');
 if(!ok)return;
 fpAcertando.add(p.bling_id);fxRender();
 try{await fxApi(`/api/flex/pedidos/${encodeURIComponent(p.bling_id)}/acertado`,{method:'POST'});fxAviso('Estoque acertado',`Pedido ${fpSemPecaNumero(p)}.`);}
 catch(e){fxAviso('Não foi possível marcar',fxErroTexto(e),true);}
 finally{fpAcertando.delete(p.bling_id);fpCarregarTudo();}
}
function fpFiltrar(mudanca){fpF={...fpF,...mudanca};fpPagina=1;fxRender();}
function fpLimpar(){fpBusca='';fpF={...FP_FILTRO_PADRAO};fpCartao='all';fpPagina=1;fxRender();}

// ─── Desenho ─────────────────────────────────────────────────────────────────────────────────────
const FP_ICONE_COPIAR=lucide(12,'<rect width="14" height="14" x="8" y="8" rx="2" ry="2"/><path d="M4 16c-1.1 0-2-.9-2-2V4c0-1.1.9-2 2-2h10c1.1 0 2 .9 2 2"/>');
const fpCopiar=(texto,oque)=>`<button type="button" class="fp-copiar" data-copy="${esc(texto)}" title="Copiar ${esc(oque)}" aria-label="Copiar ${esc(oque)}">${FP_ICONE_COPIAR}</button>`;
function fpDataMenu(){
 const open=fpMenu==='data',on=!!(fpF.de||fpF.ate);
 const linha=(k,label,valor)=>`<label class="pv-data-linha"><span>${label}</span><input type="date" data-fp-data="${k}" data-fx-focus="fp-data-${k}" value="${esc(valor)}" aria-label="Data ${k==='de'?'de':'até'}"></label>`;
 const menu=open?`<div class="catalog-bar-menu lst-menu fx-menu pv-menu-data" data-fp-menu-box="data" role="group" aria-label="Data"><div class="catalog-bar-menu-head"><button type="button" data-fp-data-limpar>Limpar</button></div><div class="pv-data">${linha('de','De',fpF.de)}${linha('ate','Até',fpF.ate)}</div></div>`:'';
 return `<div class="catalog-bar-filter" data-fx-menu-wrap><button type="button" class="catalog-bar-button${on?' is-filtered':''}" data-fp-menu="data" aria-haspopup="true" aria-expanded="${open}" title="Dia do pedido">Data${catalogBarIcons.down}</button>${menu}</div>`;
}
function fpMenuUnico(key,label,opcoes,valor,extra={}){return fxMenuUnico(key,label,opcoes,valor,extra).replaceAll('data-fx-menu-box=','data-fp-menu-box=').replaceAll('data-fx-menu=','data-fp-menu=').replaceAll('data-fx-opcao=','data-fp-opcao=');}
function fpBarra(total){
 const contas=[...new Set(fpRows.map(c=>c.conta||'').filter(Boolean))].sort((a,b)=>a.localeCompare(b,'pt-BR'));
 const situacoes=[...new Set(fpRows.map(c=>c.status_bling||''))].sort((a,b)=>a.localeCompare(b,'pt-BR'));
 const antes=fxMenu;fxMenu=fpMenu;
 const filtros=fpMenuUnico('plataforma','Plataforma',[['','Mercado Livre e Shopee'],['ml','Mercado Livre'],['shopee','Shopee']],fpF.plataforma)
  +fpMenuUnico('conta','Conta',[['','Todas'],...contas.map(c=>[c,c])],fpF.conta)
  +fpMenuUnico('mostrar','Mostrar',[['acompanhar','A acompanhar','a acompanhar'],['tudo','Tudo','tudo']],fpF.mostrar,{sempre:true,title:'A acompanhar: esconde os pedidos que já chegaram ao fim (resolvidos) e não pedem monitoramento'})
  +fpMenuUnico('situacao','Situação',[['','Todas'],...situacoes.map(s=>[s||'(sem)',s||'sem situação'])],fpF.situacao);
 fxMenu=antes;
 const limpar=fpFiltrosAtivos()?'<button type="button" class="lst-link fx-limpar" data-fp-limpar>limpar</button>':'';
 return `<form id="fp-bar" class="catalog-bar fx-bar" role="search" data-fp-bar><label class="catalog-bar-search">${catalogBarIcons.search}<input name="query" data-fp-busca data-fx-focus="fp-busca" value="${esc(fpBusca)}" maxlength="120" placeholder="Buscar pedido, produto, SKU, conta, rastreio..." aria-label="Buscar pedido, produto, SKU, conta ou rastreio" autocomplete="off"></label>${filtros}${fpDataMenu()}${limpar}<button type="button" class="catalog-bar-button catalog-bar-primary" ${fxPodeAgir()?'data-fp-motor':'data-fp-atualizar'} ${fpLoading||fpMotor?'disabled':''} title="${fxPodeAgir()?'Relê as plataformas, aplica a situação pela regra e recarrega a lista (pede confirmação; a tela também se atualiza sozinha a cada 30 s)':'Relê a lista (a tela também se atualiza sozinha a cada 30 s)'}">${catalogBarIcons.refresh}${fpMotor?'Atualizando…':'Atualizar'}</button>${fpBarraAcoes(total)}<div class="catalog-bar-end"><span class="catalog-bar-count" data-fp-count>${qty(total)} de ${qty(fpRows.length)} pedidos</span></div></form>`;
}
function fpCartoesHtml(){
 const base=fpBase().filter(fpNaSituacao),n=k=>base.filter(c=>fpNoCartao(c,k)).length;
 const lista=[['all',fpF.mostrar==='tudo'?'Pedidos':'A acompanhar',base.length,'','mostrar todos'],['sem_regra','Sem regra (decidir)',n('sem_regra'),'ambar','combinação que nenhuma regra da aba Status cobre'],['monitorar','Monitorar',n('monitorar'),'azul','a regra da aba Status pede acompanhar'],['problemas','Problemas',n('problemas'),'vermelho','situação = Problemas'],['chamado','Com chamado',n('chamado'),'','tem protocolo ou chamado na aba Chamados']];
 return `<div class="fx-cartoes" data-fp-cartoes>${lista.map(([k,label,num,cor,dica])=>`<button type="button" class="fx-cartao${fpCartao===k?' is-on':''}" data-fp-cartao="${k}" aria-pressed="${fpCartao===k}" title="${esc(fpCartao===k&&k!=='all'?'tirar o filtro':`filtrar: ${dica}`)}"><span class="fx-cartao-nome">${esc(label)}</span><strong class="fx-cartao-n${cor&&num?` fx-${cor}-texto`:''}">${qty(num)}</strong></button>`).join('')}</div>`;
}
function fpEtiquetasHtml(){
 const cont=new Map();for(const r of fpBase().filter(c=>fpNoCartao(c,fpCartao)))cont.set(r.status_bling||'',(cont.get(r.status_bling||'')||0)+1);
 const itens=[...cont.entries()].sort((a,b)=>b[1]-a[1]);if(!itens.length)return '';
 return `<div class="fp-etiquetas" data-fp-etiquetas><strong>Situação dos casos</strong>${itens.map(([s,n])=>{const v=s||'(sem)';return `<button type="button" class="fp-etiqueta${fpF.situacao===v?' is-on':''}" data-fp-situacao="${esc(v)}" aria-pressed="${fpF.situacao===v}"><i class="fx-ponto fx-${fpSituacaoCor(s)}-fundo"></i>${qty(n)} ${esc(s||'sem situação')}</button>`;}).join('')}<span class="fx-nota">clique numa etiqueta ou num cartão para filtrar</span></div>`;
}
function fpTrackenCelula(c){
 const t=c.tracken,partes=[];
 if(t?.achado){
  partes.push(`<span class="fp-forte ${t.entregue_em?'fx-verde-texto':t.problema?'fx-vermelho-texto':''}">${esc(t.status||'—')}</span>`);
  partes.push(t.entregue_em?`<span class="fx-verde-texto">entregue ${esc(fxDataHora(t.entregue_em))}</span>`:`<span class="fx-cinza-texto fp-duas-linhas">${esc(t.ultimo_evento||'')}${t.ultimo_em?` · ${esc(fxDataHora(t.ultimo_em))}`:''}</span>`);
  if(t.tentativas)partes.push(`<span class="fx-vermelho-texto is-forte">${qty(t.tentativas)} tentativa(s)</span>`);
 }else partes.push(`<span class="fx-cinza-texto">${t?esc(t.erro||'ainda não está na transportadora'):'—'}</span>`);
 const cep=fpCepAviso(c);if(cep)partes.push(`<span class="fx-ambar-texto" data-fp-cep${fxTip(fpCepTitulo(c))}>${esc(cep)}</span>`);
 if(c.rastreio)partes.push(`<span class="fp-rastreio"><span class="pv-mono">${esc(c.rastreio)}</span>${fpCopiar(c.rastreio,'o rastreio')}</span>`);
 if(c.volta_localizacao)partes.push(`<span class="${c.volta_grave?'fx-vermelho-texto is-forte':'fx-cinza-texto'}"${fxTip(fpVoltaTitulo(c))}>Devolução: ${esc(c.volta_localizacao)}</span>`);
 return `<td class="fp-tracken" data-fp-tracken${fxTip(fpTrackenTitulo(c))}>${partes.join('')}</td>`;
}
function fpLinha(c){
 const atencao=fpPrecisaAtencao(c),aberto=fpRaio===c.id,produtos=c.produtos||[],alerta=fpAlerta(c),chave=fpChave(c),ocupado=fpAtualizando.has(c.id),sit=fpSituacaoChamado(c);
 const cls=[aberto?'is-open':'',!aberto&&atencao?'is-atencao':''].filter(Boolean).join(' ');
 const skus=produtos.length?produtos.slice(0,3).map(p=>`<span class="fp-item pv-mono">${esc(p.sku||'—')}</span>`).join(''):'<span class="fx-cinza-texto">—</span>';
 const nomes=produtos.length?produtos.slice(0,3).map(p=>`<span class="fp-item fp-duas-linhas">${esc(p.nome||'—')}${p.quantidade&&p.quantidade>1?` <strong>×${qty(p.quantidade)}</strong>`:''}</span>`).join('')+(produtos.length>3?`<span class="fx-menor">+${produtos.length-3} item(ns)</span>`:''):'<span class="fx-cinza-texto">—</span>';
 const status=`<td class="fp-status"${fxTip(fpStatusLinhas(c).map(l=>`${l.quando?`${l.aprox?'~':''}${l.quando} · `:''}${l.rotulo}: ${l.valor}`).join('\n')||chave)}><span class="fp-status-texto">${esc(chave||'—')}${chave?fpCopiar(chave,'o status (a chave da aba Status)'):''}${fpPodeAtualizar(c)?`<button type="button" class="fp-copiar" data-fp-atualizar-status="${esc(c.id)}" ${ocupado?'disabled':''} title="Consulta a plataforma agora e atualiza o status deste pedido" aria-label="Atualizar o status">${lucide(12,'<path d="M3 12a9 9 0 0 1 9-9 9.75 9.75 0 0 1 6.74 2.74L21 8"/><path d="M21 3v5h-5"/><path d="M21 12a9 9 0 0 1-9 9 9.75 9.75 0 0 1-6.74-2.74L3 16"/><path d="M8 16H3v5"/>')}</button>`:''}</span>${fpStatusDesde(c)?`<span class="fx-menor">${esc(fpStatusDesde(c))}</span>`:''}</td>`;
 const chamado=`<td class="fx-centro">${sit?fxChip(sit,sit==='Aberto'?'azul':'cinza'):fpProblemaSemChamado(c)?'':'<span class="fx-cinza-texto">—</span>'}${fpProblemaSemChamado(c)?'<span class="fp-sem-chamado" title="Situação Problemas e nenhum chamado aberto: ninguém está olhando este pedido">sem chamado aberto</span>':''}${fpNaoEntregouLinha(c)}</td>`;
 const regra=`<td class="fx-centro">${atencao?fxChip('sem regra Flex','ambar'):c.acao_monitorar?fxChip('monitorar','azul'):'<span class="fx-cinza-texto">—</span>'}</td>`;
 return `<tr data-fp-row="${esc(c.id)}"${cls?` class="${cls}"`:''}${atencao?' title="Pedido Flex sem regra na aba Status para esta combinação"':''}><td class="fx-centro fx-cinza-texto"${fxTip(fpDia(c.data))}>${esc(fpDia(c.data).slice(0,5))}</td><td class="fx-centro pv-mono fp-plataforma-numero"${fxTip(fpNumero(c))}>${c.pedido_marketplace?`${fpMarca(c)}<span>${esc(c.pedido_marketplace)}</span>${fpCopiar(c.pedido_marketplace,'o número do pedido na plataforma')}`:esc(c.pedido_bling||'—')}</td>`
  +`<td class="fx-centro"><span class="fx-conta-nome"${fxTip(c.conta)}>${esc(c.conta||'—')}</span>${alerta?`<span class="fp-sem-peca"${fxTip(alerta)}>sem peça em ${esc(fpCidade(c))}</span>`:''}</td><td${fxTip(c.cliente_nome)}><span class="fp-duas-linhas">${esc(c.cliente_nome||'—')}</span></td>`
  +`<td${fxTip(fpProdutoTitulo(c))}>${skus}</td><td${fxTip(fpProdutoTitulo(c))}>${nomes}</td>${status}<td class="fx-centro">${c.status_bling?`<span class="fp-situacao fp-${fpSituacaoCor(c.status_bling)}"${fxTip(c.status_bling)}>${esc(c.status_bling)}</span>`:'<span class="fx-cinza-texto">—</span>'}</td>${fpTrackenCelula(c)}${chamado}${regra}<td class="pv-resto" aria-hidden="true"></td></tr>`;
}
function fpTabela(linhas){
 const head=['Data','Pedido','Conta','Cliente','SKU','Produto','Status','Situação','Transportadora','Chamado','Regra'];
 const dicas={Pedido:'Número do pedido na plataforma',Cliente:'Nome do cliente (destinatário do pedido)',SKU:'SKU da venda (o que saiu do estoque)',Status:'Status na plataforma (passe o mouse para ver campo a campo e desde quando)',Transportadora:'O que a transportadora do Flex (TRACKen) diz do pacote — lido de 30 em 30 min no rastreio dela',Regra:'Regra da aba Status para a combinação deste pedido'};
 const centro=new Set(['Data','Pedido','Conta','Situação','Chamado','Regra']);
 const body=linhas.length?linhas.map(fpLinha).join(''):`<tr class="fx-vazio"><td colspan="12">${fpLoading?'Carregando os pedidos…':fpErro&&!fpLido?'Não foi possível ler os pedidos agora.':fpRows.length?'Nenhum pedido com esses filtros.':'Nenhum pedido Flex.'}</td></tr>`;
 return `<div class="p2-frame p2-list-frame fx-frame${fpLoading&&linhas.length?' is-loading':''}" data-fp-frame><table class="p2-grid fx-grid fp-grid"><colgroup><col class="fp-col-data"><col class="fp-col-pedido"><col class="fp-col-conta"><col class="fp-col-cliente"><col class="fp-col-sku"><col class="fp-col-produto"><col class="fp-col-status"><col class="fp-col-situacao"><col class="fp-col-tracken"><col class="fp-col-chamado"><col class="fp-col-regra"><col class="pv-col-resto"></colgroup><thead><tr>${head.map(h=>`<th${centro.has(h)?' class="fx-centro"':''}${fxTip(dicas[h])}>${h}</th>`).join('')}<th class="pv-resto" aria-hidden="true"></th></tr></thead><tbody>${body}</tbody></table></div>`;
}
function fpRodape(total){
 const paginas=Math.max(1,Math.ceil(total/FP_POR_PAGINA));
 const legenda=`Pedidos Flex saem de ${fxCidade()} (estoque .${fxLoteLocal()}). Clique na linha abre o Raio-X do pedido à direita (rastreio, SKU, histórico do status, transportadora e chamado). Vermelho = combinação sem regra na aba Status.`;
 const pager=total>FP_POR_PAGINA?`<div><span>página ${fpPagina} de ${paginas}</span><button type="button" class="lst-page" data-fp-pagina="-1" ${fpPagina<=1?'disabled':''}>Anterior</button><button type="button" class="lst-page" data-fp-pagina="1" ${fpPagina>=paginas?'disabled':''}>Próxima</button></div>`:'';
 return `<div class="lst-pager fx-pager"><span class="fx-legenda">${esc(legenda)}</span>${pager}</div>`;
}
// O que depende de uma pessoa agora: o que é um a um abre o Raio-X; o resto vira grupo e filtra o cartão.
function fpAgirHtml(){
 const base=fpBase(),out=[],lista=rs=>rs.slice(0,3).map(fpNumero).join(' · ')+(rs.length>3?' …':'');
 const sem=base.filter(fpProblemaSemChamado);
 if(sem.length)out.push({chave:'problemas_sem_chamado',cor:'vermelho',grave:true,titulo:`Problemas sem chamado · ${sem.length}`,detalhe:`ninguém olhando · ${lista(sem)}`,cartao:'problemas_sem_chamado'});
 for(const c of base.filter(r=>r.volta_grave).slice(0,3))out.push({chave:`grave-${c.id}`,cor:'vermelho',titulo:`${fpNumero(c)} · ${c.volta_localizacao||'ocorrência grave'}`,html:`${fpNumeroHtml(c)} · ${esc(c.volta_localizacao||'ocorrência grave')}`,detalhe:`${c.conta||'—'} · pacote da devolução`,linha:c.id});
 for(const c of base.filter(r=>fpAlerta(r)).slice(0,2))out.push({chave:`flex-${c.id}`,cor:'vermelho',titulo:`${fpNumero(c)} · Flex sem peça em ${fpCidade(c)}`,html:`${fpNumeroHtml(c)} · Flex sem peça em ${esc(fpCidade(c))}`,detalhe:fpAlerta(c)||'',linha:c.id});
 const grupo=(k,cor,titulo,detalhe)=>{const rs=base.filter(c=>fpNoCartao(c,k));if(rs.length)out.push({chave:k,cor,titulo:`${titulo} · ${rs.length}`,detalhe,cartao:k});};
 grupo('sem_regra','ambar','Sem regra','combinação nova: decidir na aba Status');
 grupo('divergencia','ambar','Divergência','a plataforma e o rastreio dizem coisas diferentes');
 grupo('correios_parado','ambar','Correios parados',`sem movimento há mais de ${FP_PARADO_DIAS} dias`);
 grupo('monitorar','azul','Monitorar','a regra pede acompanhar');
 return fxCaixa('Onde agir hoje',`<div class="fx-agir">${out.length?out.map(a=>`<div class="fx-agir-item${a.grave?' is-grave':''}" data-fp-agir="${esc(a.chave)}"><i class="fx-ponto fx-${a.cor}-fundo"></i><div class="fx-agir-texto"><strong${fxTip(a.titulo)}>${a.html||esc(a.titulo)}</strong><span${fxTip(a.detalhe)}>${esc(a.detalhe)}</span></div><button type="button" class="fx-ver" ${a.linha?`data-fp-abrir="${esc(a.linha)}">Abrir`:`data-fp-cartao="${a.cartao}" data-fp-forcar>Ver`}</button></div>`).join(''):'<p class="fx-nada">nada pra agir agora</p>'}</div>`,'data-fp-onde-agir');
}
// O corpo do Raio-X de um caso, sem a moldura. 03/12/2026: é ele que o painel "Envio" do Pedidos desenha
// para o pedido Flex (pedidos2-paineis.js: pvEnvioHtml), com os mesmos botões.
function fpRaioCorpo(c){
 const campo=(rotulo,valor)=>`<div class="fp-campo"><span class="fx-cinza-texto">${rotulo}</span> ${valor}</div>`,secao=(titulo,corpo,attr='')=>`<section class="fp-secao" ${attr}><h4>${titulo}</h4>${corpo}</section>`;
 const alerta=fpAlerta(c),linhas=fpStatusLinhas(c),chave=fpChave(c),t=c.tracken,volta=c.volta_rastreio||c.volta_localizacao;
 const topo=`<div class="fp-raio-topo"><strong>${esc(c.conta||'—')}</strong> <span class="fx-cinza-texto">· ${esc(c.plataforma||'—')} · ${esc(fpDia(c.data))}</span>${campo('Pedido na plataforma:',c.pedido_marketplace?`<span class="pv-mono">${esc(c.pedido_marketplace)}</span>${fpCopiar(c.pedido_marketplace,'o número do pedido na plataforma')}`:'—')}${c.cliente_nome?campo('Cliente:',esc(c.cliente_nome)):''}${alerta?`<p class="fx-vermelho-texto is-forte">Flex sem peça em ${esc(fpCidade(c))}: ${esc(alerta)}</p>`:''}</div>`;
 const produtos=secao('Produtos',(c.produtos||[]).length?c.produtos.map(p=>`<div class="fp-produto"><span>${esc(p.nome||'—')}${p.quantidade&&p.quantidade>1?` ×${qty(p.quantidade)}`:''}</span><span class="pv-mono fx-cinza-texto">${esc(p.sku||'—')}</span></div>`).join(''):'<span class="fx-cinza-texto">—</span>');
 const status=secao('Status na plataforma',(linhas.length?`<div class="pv-status-linhas">${linhas.map(l=>`<div class="pv-status-linha"><span class="pv-status-quando"${l.aprox?' title="Data aproximada: a plataforma não informa a hora exata deste campo"':''}><span class="pv-status-aprox">${l.aprox?'~':''}</span>${esc(l.quando||'—')}</span><span class="pv-status-oque"><span class="fx-cinza-texto">${esc(l.rotulo||'')}:</span> ${esc(l.valor??'—')}</span></div>`).join('')}</div>${linhas.some(l=>l.aprox)?'<p class="fx-nota">~ data aproximada: a plataforma não informa a hora exata deste campo.</p>':''}`:`<div>${esc(chave||'—')}</div>`)
  +(chave?`<p class="fx-nota fp-chave">Chave: ${esc(chave)}${fpCopiar(chave,'a chave (para colar na aba Status)')}</p>`:'')+(c.status_lido_em?`<p class="fx-nota" title="Última consulta à plataforma: ${esc(fxDataHora(c.status_lido_em))}">lido ${esc(fxDesde(c.status_lido_em))}</p>`:'')
  +(fpPodeAtualizar(c)?`<div class="fp-botoes"><button type="button" class="fx-botao" data-fp-atualizar-status="${esc(c.id)}" ${fpAtualizando.has(c.id)?'disabled':''}>${fpAtualizando.has(c.id)?'Consultando…':'Atualizar status'}</button></div>`:''));
 const envio=secao('Envio',(volta?`<div class="${c.volta_grave?'fx-vermelho-texto is-forte':''}"${fxTip(fpVoltaTitulo(c))}>Devolução: ${esc(fpVoltaTitulo(c))}</div>`:'')+campo(volta?'Rastreio (ida):':'Rastreio:',c.rastreio?`<span class="pv-mono">${esc(c.rastreio)}</span>${fpCopiar(c.rastreio,'o rastreio')}`:'—')
  +(fpCepAviso(c)?`<p class="fx-ambar-texto"${fxTip(fpCepTitulo(c))}>${esc(fpCepAviso(c))}</p>`:'')+(c.envio_tipo?campo('Tipo de envio na plataforma:',esc(c.envio_tipo)):'')+fpEnvioBotoes(c));
 const regra=fpPrecisaAtencao(c)?'<strong class="fx-ambar-texto">nenhuma</strong> — pedido Flex: falta a regra desta combinação; decidir na aba Status.':(c.acao_resumo||[]).length?esc(c.acao_resumo.map(fpRegraTexto).join(' · ')):'—';
 const situacao=secao('Situação',`<span class="fp-situacao fp-${fpSituacaoCor(c.status_bling)}">${esc(c.status_bling||'sem situação')}</span>${c.divergencia?`<p class="fx-ambar-texto">Divergência: ${esc(c.divergencia)}</p>`:''}${campo('Regra da aba Status:',`${regra}${c.acao_monitorar?` ${fxChip('monitorar','azul')}`:''}`)}${fpRegraBotoes(c)}`);
 let tr;
 if(t?.achado)tr=`<div><strong class="${t.entregue_em?'fx-verde-texto':t.problema?'fx-vermelho-texto':''}">${esc(t.status||'—')}</strong> <span class="fx-cinza-texto">· remessa ${esc(t.remessa||'—')}</span></div>${t.previsao?`<div class="fx-cinza-texto">Previsão: ${esc(fpDia(t.previsao)||fxDataHora(t.previsao))}</div>`:''}${t.entregue_em?`<div class="fx-verde-texto">Entregue ${esc(fxDataHora(t.entregue_em))}${t.recebedor?` · recebido por ${esc(t.recebedor)}`:''}</div>`:''}${t.observacao?`<div class="fx-cinza-texto">Observação da entrega: ${esc(t.observacao)}</div>`:''}${t.tentativas?`<div class="fx-vermelho-texto is-forte">${qty(t.tentativas)} tentativa(s) sem entrega</div>`:''}<ol class="fp-historico">${[...(t.historico||[])].reverse().map(e=>`<li><span class="fx-cinza-texto">${esc(e.em?fxDataHora(e.em):'—')}</span> · ${esc(e.descricao||'')}${e.observacao?` <span class="fx-cinza-texto">(${esc(e.observacao)})</span>`:''}</li>`).join('')}</ol>`;
 else tr=`<div class="fx-cinza-texto">${t?esc(t.erro||'A transportadora ainda não tem este pedido.'):'Ainda não consultado — a tela consulta ao abrir o Flex e de 30 em 30 min, ou clique em Atualizar.'}</div>`;
 const tracken=secao('Transportadora do Flex (TRACKen)',tr+(t?.lido_em?`<p class="fx-nota">conferido ${esc(fxDataHora(t.lido_em))}</p>`:'')+fpTrackenBotoes(c),'data-fp-raio-tracken');
 const protocolo=String(c.chamado||c.chamado_aba?.chamado||'').trim(),sit=fpSituacaoChamado(c);
 const chamado=secao('Chamado',(protocolo||c.chamado_aba?`${campo('Protocolo:',protocolo?`<span class="pv-mono">${esc(protocolo)}</span>${fpCopiar(protocolo,'o protocolo')}`:'—')}${sit?campo('Estado:',fxChip(sit,sit==='Aberto'?'azul':'cinza')):''}`:fpProblemaSemChamado(c)?'<span class="fp-sem-chamado">sem chamado aberto</span>':'<span class="fx-cinza-texto">sem chamado</span>')+(fpChamadoAbaTexto(c)?`<p class="fx-nota" data-fp-chamado-aba>${esc(fpChamadoAbaTexto(c))}</p>`:'')+(fpChamadoAutoAviso(c)?`<p class="${c.chamado_auto_erro==='encaminhado_ao_robo'?'fx-ambar-texto':'fx-vermelho-texto'}" data-fp-chamado-auto>${esc(fpChamadoAutoAviso(c))}</p>`:'')+fpChamadoBotoes(c),'data-fp-raio-chamado');
 const observacao=c.observacao?secao('Observação',`<div class="fp-observacao">${esc(c.observacao)}</div>`):'',pe=`<div class="fp-raio-pe"><button type="button" class="fx-botao" data-fp-editar="${esc(c.id)}" title="${fxPodeAgir()?'Corrigir os dados do caso (rastreio, chamado, situação, observação) ou remover o caso':'Ver os dados do caso (só leitura)'}">${fxPodeAgir()?'Editar caso':'Ver caso'}</button></div>`;
 return `<div class="fp-raio">${topo}${produtos}${status}${envio}${situacao}${tracken}${chamado}${observacao}</div>${pe}`;
}
function fpRaioHtml(){
 const c=fpRaio?fpRows.find(x=>x.id===fpRaio):null;
 if(!c)return fxCaixa('Raio-X','<p class="fx-nada fp-raio-vazio">Clique num pedido para ver o Raio-X: rastreio de ida e de volta, SKU, histórico do status, transportadora e chamado.</p>','data-fp-raio');
 return fxCaixa(`Raio-X · ${fpNumeroHtml(c)}<button type="button" class="fp-fechar" data-fp-raio-fechar title="Fechar o Raio-X" aria-label="Fechar o Raio-X">×</button>`,fpRaioCorpo(c),'data-fp-raio');
}
function fpSemPecaHtml(){
 if(!fpSemPeca.length)return '';
 const cidade=fxCidade(),lote=fxLoteLocal(),age=fxPodeAgir(),vencido=p=>{const d=fxData(p.prazo);return !!d&&d.getTime()<Date.now();};
 const linhas=fpSemPeca.map(p=>`<tr data-fp-sem-peca="${esc(p.bling_id)}"><td>${storeMarks[String(p.plataforma||'').toLowerCase()]?storeMark(p.plataforma):''}${fpSemPecaNum(p)?`<button type="button" class="lst-link pv-mono fp-forte" data-fp-buscar="${esc(fpSemPecaNum(p))}" title="Mostrar este pedido na lista Pedidos Flex">${esc(fpSemPecaNum(p))}</button>`:'<span class="fx-cinza-texto">—</span>'}<span class="fx-menor"${fxTip(fxDataHora(p.detectado_em))}>visto ${esc(fxDesde(p.detectado_em))}</span></td><td>${esc(p.conta||'—')}<span class="fx-menor">${esc(fxPlataforma(p.plataforma))}</span></td><td class="pv-mono">${(p.skus||[]).length?p.skus.map(s=>`<span class="fp-item">${esc(s)}</span>`).join(''):'<span class="fx-cinza-texto">—</span>'}</td>`
  +`<td class="${vencido(p)?'fx-vermelho-texto is-forte':''}">${p.prazo?esc(fxCurto(p.prazo)):'—'}${vencido(p)?'<span class="fx-menor fx-vermelho-texto">prazo vencido</span>':''}</td><td class="fp-falta">${p.acerto_pendente?`<span class="fx-vermelho-texto is-forte">Já saiu sem passar pelo .${esc(p.lote||lote)} — acerte o estoque (transferência para o .${esc(p.lote||lote)}).</span>`:''}${p.alerta?`<span>${esc(p.alerta)}</span>`:''}${!p.alerta&&!p.acerto_pendente?'—':''}</td>`
  +(age?`<td>${p.acerto_pendente?`<button type="button" class="fx-aprovar" data-fp-acertado="${esc(p.bling_id)}" ${fpAcertando.has(p.bling_id)?'disabled':''} title="Já transferi a peça para o .${esc(p.lote||lote)}: parar de descontar este pedido">Estoque acertado</button>`:'<span class="fx-cinza-texto">—</span>'}</td>`:'')+'</tr>').join('');
 return `<section class="p2-frame fp-sem-peca-quadro" id="fp-sem-peca" data-fp-sem-peca-quadro><h3 class="fx-caixa-titulo">Pedidos Flex sem peça em ${esc(cidade)} · ${fpSemPeca.length}</h3><p class="fx-nota fx-pad">Pedidos Flex saem de ${esc(cidade)}. Nestes, o estoque .${esc(lote)} não tinha a peça e o sistema NÃO trocou o lote. Decida: separar em ${esc(cidade)}, transferir a peça para o .${esc(lote)} ou cancelar o pedido. Os que já <strong>saíram</strong> sem passar pelo .${esc(lote)} ficam aqui até alguém acertar o estoque (baixou outro lote): até lá o sistema desconta o pedido das peças livres em ${esc(cidade)}.</p><div class="fp-sem-peca-moldura"><table class="p2-grid fx-grid fp-sem-peca-grid"><thead><tr><th title="Número do pedido na plataforma">Pedido</th><th>Conta</th><th>SKU</th><th title="Prazo para despachar dado pela plataforma">Despachar até</th><th>O que falta</th>${age?'<th>Ação</th>':''}</tr></thead><tbody>${linhas}</tbody></table></div></section>`;
}
function flexPedidosPage(){
 fpEnsure();
 const filtradas=fpFiltradas(),paginas=Math.max(1,Math.ceil(filtradas.length/FP_POR_PAGINA));if(fpPagina>paginas)fpPagina=paginas;
 const pagina=filtradas.slice((fpPagina-1)*FP_POR_PAGINA,fpPagina*FP_POR_PAGINA),nAlertas=Object.keys(fpAlertas).length;
 const erro=fpErro?`<p class="lst-erro" role="alert">${esc(fpErro)} <button type="button" class="lst-link" data-fp-atualizar>Tentar de novo</button></p>`:'';
 const aviso=nAlertas?`<p class="fp-aviso"><button type="button" class="fp-aviso-botao" data-fp-ir-sem-peca title="Ver o quadro dos pedidos Flex sem peça em ${esc(fxCidade())} (embaixo da lista)">${qty(nAlertas)} pedido(s) Flex sem peça em ${esc(fxCidade())}</button></p>`:'';
 const titulo=`<p class="fx-subtitulo">Pedidos Flex — ${fpF.mostrar==='tudo'?'todos os pedidos':'casos a acompanhar'} <span>o que a plataforma diz × a situação do pedido × o que a transportadora diz</span></p>`;
 return `${fpBarra(filtradas.length)}${aviso}${fpCartoesHtml()}${fpEtiquetasHtml()}${erro}<div class="fx-split"><div class="fx-split-list">${titulo}${fpTabela(pagina)}${fpRodape(filtradas.length)}${fpSemPecaHtml()}</div><aside class="fx-lado" aria-label="Pedidos Flex: onde agir e Raio-X">${fpAgirHtml()}${fpRaioHtml()}</aside></div>`;
}

document.addEventListener('click',e=>{
 if(!flexOnTab()||flexSubDe()!=='pedidos')return;
 const menu=e.target.closest('[data-fp-menu]');
 if(menu){fpMenu=fpMenu===menu.dataset.fpMenu?'':menu.dataset.fpMenu;fxRender();return;}
 if(fpMenu&&!e.target.closest('[data-fp-menu-box]')){fpMenu='';fxRender();}
 // Copiar não abre o Raio-X (a cópia em si é a do [data-copy] de todas as telas).
 if(e.target.closest('[data-copy]'))return;
 if(e.target.closest('[data-fp-limpar]')){fpLimpar();return;}
 if(e.target.closest('[data-fp-data-limpar]')){fpFiltrar({de:'',ate:''});return;}
 if(e.target.closest('[data-fp-atualizar]')){fpCarregarTudo();return;}
 if(e.target.closest('[data-fp-ir-sem-peca]')){document.getElementById('fp-sem-peca')?.scrollIntoView({behavior:'smooth',block:'start'});return;}
 const status=e.target.closest('[data-fp-atualizar-status]');if(status){if(!status.disabled)fpAtualizarStatus(status.dataset.fpAtualizarStatus);return;}
 const acertado=e.target.closest('[data-fp-acertado]');if(acertado){fpMarcarAcertado(acertado.dataset.fpAcertado);return;}
 const buscar=e.target.closest('[data-fp-buscar]');
 if(buscar){fpBusca=buscar.dataset.fpBuscar;fpF={...fpF,busca:fpBusca.trim(),mostrar:'tudo'};fpCartao='all';fpPagina=1;fxRender();try{window.scrollTo({top:0,behavior:'smooth'});}catch(_){}return;}
 const cartao=e.target.closest('[data-fp-cartao]');
 if(cartao){const k=cartao.dataset.fpCartao;if(cartao.hasAttribute('data-fp-forcar')&&fpCartao===k)return;fpCartao=fpCartao===k&&!cartao.hasAttribute('data-fp-forcar')?'all':k;fpPagina=1;fxRender();return;}
 const situacao=e.target.closest('[data-fp-situacao]');
 if(situacao){const v=situacao.dataset.fpSituacao;fpFiltrar({situacao:fpF.situacao===v?'':v});return;}
 const pagina=e.target.closest('[data-fp-pagina]');
 if(pagina){if(pagina.disabled)return;fpPagina=Math.max(1,fpPagina+Number(pagina.dataset.fpPagina));fxRender();return;}
 if(e.target.closest('[data-fp-raio-fechar]')){fpRaio='';fxRender();return;}
 const abrir=e.target.closest('[data-fp-abrir]');if(abrir){fpRaio=abrir.dataset.fpAbrir;fxRender();return;}
 const row=e.target.closest('tr[data-fp-row]');
 if(row&&!e.target.closest('button,a,input')){fpRaio=fpRaio===row.dataset.fpRow?'':row.dataset.fpRow;fxRender();}
});
document.addEventListener('change',e=>{
 if(!flexOnTab()||flexSubDe()!=='pedidos')return;
 const t=e.target;
 if(t.matches?.('[data-fp-opcao]')){fpMenu='';fpFiltrar({[t.dataset.fpOpcao]:t.value});return;}
 if(t.matches?.('[data-fp-data]')){fpFiltrar({[t.dataset.fpData]:t.value});}
});
document.addEventListener('input',e=>{
 if(!flexOnTab()||flexSubDe()!=='pedidos'||!e.target.matches?.('[data-fp-busca]'))return;
 fpBusca=e.target.value;if(fpBuscaTimer)clearTimeout(fpBuscaTimer);
 fpBuscaTimer=setTimeout(()=>{const v=fpBusca.trim();if(v!==fpF.busca&&flexOnTab())fpFiltrar({busca:v});},250);
});
document.addEventListener('keydown',e=>{
 if(e.key!=='Escape'||!flexOnTab()||flexSubDe()!=='pedidos')return;
 if(fpMenu){fpMenu='';fxRender();}else if(fpRaio){fpRaio='';fxRender();}
});
