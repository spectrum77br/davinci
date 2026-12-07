'use strict';
// Produtos 2 › Flex, dentro da aba Anúncios (02/12/2026; nasceu como aba própria na navegação de cima e o
// dono pediu para testar dentro de Anúncios: a linha de vistas é flexSubTabs). Pedido do dono: a parte de Flex da Logística também aqui, "seguindo
// o padrão visual da tela mas com a mesma ideia de disposição: Pedidos Flex e Anúncios Flex… preste
// atenção em cada ponto e ação, pois futuramente o de logística sai e o flex é controlado só pela tela
// de produto". A Logística segue igual; as duas telas chamam AS MESMAS rotas do DaVinci com o login da
// pessoa (/api/flex/…, credentials same-origin). Nada aqui chama o Mercado Livre nem a Shopee: tudo passa
// pelo motor do Flex no servidor, que respeita o modo (em "só observando" nada é escrito nas plataformas).
//
// As vistas do Flex só aparecem para quem vê o Flex (GET /api/flex/acesso responde 200); `pode_agir` da mesma rota
// (quem edita a Logística) libera os botões que mexem. Duas vistas, como na Logística:
//   • Pedidos Flex  — flex-pedidos.js
//   • Anúncios Flex — este arquivo: tudo o que components/LogisticaFlexAnuncios.vue tem.
//
// Anúncios Flex, ponto a ponto (o mesmo da Logística):
//   barra     busca (anúncio, título ou família), Plataforma, Conta (só as da plataforma escolhida),
//             Mostrar (com peça no local / com peça para ter Flex / todos), Sistema quer, Ação, limpar,
//             Sincronizar Flex, Atualizar, "N de M anúncios", Ligar selecionados, Desligar selecionados
//   cartões   Com peça · Dá para ter Flex · Esperando aprovação · Ligados sem peça · Conta não pronta
//             (atalhos dos menus: o cartão marca o menu certo; clicar de novo volta)
//   lista     caixinha (só quem dá para ligar ou desligar), Conta, Anúncio (link, selo do status, título),
//             Família, Peças, Na plataforma, Sistema quer, Ação (Aprovar / Tentar novamente / etiqueta /
//             texto), Por quê (com recusa, desligado à mão, Shopee confirmando, último erro)
//   direita   Onde agir hoje · Contas (local de saída com "alterar", grupos que abrem) · Como o sistema
//             decide (Chaves do Flex com "alterar", Regras)
//   ações     Aprovar/Tentar novamente (um), Ligar e Desligar selecionados (um por um, com andamento),
//             Sincronizar Flex, trocar o local de saída, trocar as Chaves do Flex, andamento da emergência
//   sozinha   relê a lista a cada 60 s com a aba à vista e sem ação em curso
// Toda ação que mexe pede confirmação numa janela antes (na Logística era o confirm do navegador).

// ─── Acesso e as duas vistas ─────────────────────────────────────────────────────────────────────
let flexAcesso={state:'',ok:false,cidade:'',lote:'',podeAgir:false,promise:null};
// 02/12/2026 (pedido do dono: "o pedidos flex irá pra pedidos mesmo, só anúncios ficará em anúncios"): a
// vista "Pedidos Flex" saiu daqui e foi para o Pedidos (pedidos2.js: pvNoFlex; sem aba desde 03/12/2026). Em Anúncios fica
// só "Anúncios Flex". Qual das duas está à vista é dito pela tela aberta, não por uma escolha guardada.
// 03/12/2026: o Raio-X do Flex também abre no painel "Envio" do Pedidos (pedidos2-paineis.js). Com ele
// aberto as ações do Flex valem (os mesmos cliques, pelas mesmas rotas) e o redesenho é só o do painel.
const flexNoPainel=()=>typeof pvFlexNoPainel==='function'&&pvFlexNoPainel();
const flexNosPedidos=()=>typeof pvNoFlex==='function'&&pvNoFlex()||flexNoPainel();
const flexSubDe=()=>flexNosPedidos()?'pedidos':'anuncios';
const flexOnTab=()=>page==='products'&&!editingProduct&&productsView==='flex'||flexNosPedidos();
function flexAcessoEnsure(){
 if(flexAcesso.promise)return flexAcesso.promise;
 flexAcesso.state='loading';
 flexAcesso.promise=fetch('/api/flex/acesso',{credentials:'same-origin',headers:{Accept:'application/json'}})
  .then(r=>r.ok?r.json():Promise.reject(new Error(String(r.status))))
  .then(d=>{flexAcesso={...flexAcesso,state:'ok',ok:d?.ok===true,cidade:String(d?.cidade||''),lote:String(d?.lote||''),podeAgir:d?.pode_agir===true};})
  .catch(()=>{flexAcesso={...flexAcesso,state:'sem',ok:false};if(productsView==='flex')productsView='listings';})
  .finally(()=>{if(page==='products'&&!editingProduct&&state)render();else if(flexAcesso.ok&&typeof pvVistaChegou==='function')pvVistaChegou();});
 return flexAcesso.promise;
}
async function fxApi(url,{method='GET',body}={}){
 const r=await fetch(url,{method,credentials:'same-origin',headers:{Accept:'application/json',...(body!==undefined?{'Content-Type':'application/json'}:{})},body:body!==undefined?JSON.stringify(body):undefined});
 let d=null;try{d=await r.json();}catch(_){}
 if(!r.ok){const e=new Error(String(r.status));e.status=r.status;e.detail=d&&typeof d==='object'?d.detail:null;throw e;}
 return d;
}
const fxCodigo=e=>e?.detail&&typeof e.detail==='object'&&!Array.isArray(e.detail)?e.detail.code||null:null;
const fxDetalhe=e=>e?.detail&&typeof e.detail==='object'&&!Array.isArray(e.detail)?e.detail.detalhe||null:null;
const fxErroTexto=(e,mapa={})=>{const c=Array.isArray(e?.detail)?'formulario':fxCodigo(e);return (c&&mapa[c])||fxDetalhe(e)||c||(e?.status?`erro ${e.status}`:'Sem resposta do DaVinci. Tente de novo.');};
// Um aviso: o título e as linhas numa frase só (o aviso da tela é de uma linha).
const fxAviso=(titulo,linhas=[],erro=false)=>message([titulo,...[].concat(linhas).filter(Boolean)].join(' · '),erro);
// A janela de confirmação (no lugar do confirm do navegador): resolve true só no botão de confirmar.
function fxConfirmar(titulo,linhas,ok='Confirmar'){
 return new Promise(resolve=>{
  const d=openProductDialog('fx-confirma',esc(titulo),`<div class="fx-confirma">${[].concat(linhas).filter(Boolean).map(l=>`<p>${esc(l)}</p>`).join('')}<div class="form-footer"><button type="button" class="secondary" data-fx-nao>Cancelar</button><button type="button" data-fx-sim>${esc(ok)}</button></div></div>`);
  let done=false;const fim=v=>{if(done)return;done=true;if(d.isConnected){if(typeof d.close==='function'&&d.open)d.close();else d.remove();}resolve(v);};
  d.querySelector('[data-fx-sim]').addEventListener('click',()=>fim(true));
  d.querySelector('[data-fx-nao]').addEventListener('click',()=>fim(false));
  d.addEventListener('close',()=>fim(false));
  d.querySelector('[data-fx-nao]').focus();
 });
}
const fxData=iso=>{if(!iso)return null;const d=new Date(iso);return Number.isNaN(d.getTime())?null:d;};
const fxDataHora=iso=>{const d=fxData(iso);return d?d.toLocaleString('pt-BR',{day:'2-digit',month:'2-digit',year:'numeric',hour:'2-digit',minute:'2-digit'}):'';};
const fxCurto=iso=>{const d=fxData(iso);return d?d.toLocaleString('pt-BR',{day:'2-digit',month:'2-digit',hour:'2-digit',minute:'2-digit'}):'';};
function fxDesde(iso){
 const d=fxData(iso);if(!d)return '';
 const seg=Math.floor((Date.now()-d.getTime())/1000);
 if(seg<60)return 'agora há pouco';if(seg<3600)return `há ${Math.floor(seg/60)} min`;if(seg<86400)return `há ${Math.floor(seg/3600)} h`;
 const dias=Math.floor(seg/86400);return dias===1?'há 1 dia':`há ${dias} dias`;
}
const fxPlataforma=p=>p==='ml'?'Mercado Livre':p==='shopee'?'Shopee':p||'—';
const fxNomes=n=>n.length<=1?n[0]||'':`${n.slice(0,-1).join(', ')} e ${n[n.length-1]}`;

// ─── Anúncios Flex: estado ───────────────────────────────────────────────────────────────────────
const FX_POR_PAGINA=100;
const FX_QUERES=[['','Todos'],['pode','Pode ter Flex'],['desligado','Flex desligado'],['nao_pode','Não pode ter Flex']];
const FX_ACOES=[['','Todas'],['aprovar','Aprovar'],['tentar_novamente','Tentar novamente'],['ativado','Ativado'],['desativado','Desativado'],['desliga','O sistema desliga'],['confirmando','Shopee confirmando'],['conta_nao_pronta','Conta não pronta'],['nao_conferido','Ainda não conferido']];
const FX_FILTRO_PADRAO={plataforma:'',conta:'',pecas:'com',quer:'',acao:'',busca:''};
// `fxPedida`: a primeira leitura já foi pedida (uma vez só: com a rota fora do ar a tela avisa e espera o
// "Tentar de novo", não fica pedindo sem parar). `fxLido`: alguma lista já chegou.
let fxCfg=null,fxItens=[],fxTotal=0,fxResumo={avaliados:0,ligados:0,aguardando:0,desligar:0,nao_lidos:0},fxLoading=false,fxErro='',fxSeq=0,fxLido=false,fxPedida=false;
let fxF={...FX_FILTRO_PADRAO},fxBusca='',fxPagina=1,fxMenu='';
let fxMarcados=new Set(),fxAprovando=new Set(),fxLote=null,fxSincronizando=false;
let fxEmergencia=null,fxEmergenciaTimer=null,fxBuscaTimer=null,fxTimer=null,fxRecargas=[];
let fxGruposAbertos=new Set(),fxGrupoDestaque='',fxDestaqueTimer=null;
let fxLocalForm=null,fxAjusteForm=null;
// O local de saída (o "alterar"). Nos textos, com a tag por conta valendo (M-373), a cidade e a tag são
// as da conta (`id`) ou, sem ela, as de todas: o servidor só as manda nesse caso.
const fxLocal=()=>({cidade:fxCfg?.local?.cidade||flexAcesso.cidade||'São Bernardo do Campo',lote:fxCfg?.local?.lote||flexAcesso.lote||'sp'});
const fxDaConta=id=>fxContas().find(c=>c.id===id&&c.tag);
const fxCidade=id=>(id?fxDaConta(id):fxCfg)?.cidade||fxLocal().cidade;
const fxLoteLocal=id=>(id?fxDaConta(id)?.tag:fxCfg?.lote)||fxLocal().lote;
const fxCidades=contas=>fxNomes([...new Set(contas.map(c=>fxCidade(c.id)))]);
const fxPodeAgir=()=>flexAcesso.podeAgir===true;
const fxModoDesligado=()=>!fxCfg||fxCfg.modo==='desligado';
const fxContas=()=>fxCfg?.contas||[];
const fxChave=a=>`${a.integration_id}/${a.external_id}`;
const fxContasDoFiltro=()=>fxContas().filter(c=>c.existe&&(!fxF.plataforma||c.plataforma===fxF.plataforma));
const fxFiltrosAtivos=()=>!!(fxF.plataforma||fxF.conta||fxF.quer||fxF.acao||fxBusca.trim())||fxF.pecas!=='com';

function fxQuery(){
 const q=new URLSearchParams();q.set('limit',String(FX_POR_PAGINA));q.set('offset',String((fxPagina-1)*FX_POR_PAGINA));
 if(fxF.plataforma)q.set('plataforma',fxF.plataforma);if(fxF.conta)q.set('integration_id',fxF.conta);if(fxF.busca)q.set('busca',fxF.busca);
 if(fxF.pecas)q.set('pecas',fxF.pecas);if(fxF.quer)q.set('quer',fxF.quer);if(fxF.acao)q.set('acao',fxF.acao);
 return q.toString();
}
async function fxCarregarConfig(){
 try{fxCfg=await fxApi('/api/flex/config');}catch(e){fxErro=fxErroTexto(e);}
 if(flexOnTab())fxRender();
}
// Filtro trocado rápido: só a resposta do ÚLTIMO pedido vale.
async function fxCarregarAnuncios(){
 const meu=++fxSeq;fxLoading=true;if(flexOnTab())fxRender();
 try{
  const r=await fxApi(`/api/flex/anuncios?${fxQuery()}`);
  if(meu!==fxSeq)return;
  fxItens=Array.isArray(r?.itens)?r.itens:[];fxTotal=Number(r?.total)||0;if(r?.resumo)fxResumo=r.resumo;fxErro='';fxLido=true;
 }catch(e){if(meu===fxSeq)fxErro=fxErroTexto(e);}
 finally{if(meu===fxSeq){fxLoading=false;if(flexOnTab())fxRender();}}
}
const fxCarregarTudo=()=>Promise.all([fxCarregarConfig(),fxCarregarAnuncios()]);
// Filtro mudou: volta à 1ª página e relê. A conta de outra plataforma solta; "O sistema desliga" é o
// anúncio SEM peça, então solta o filtro de peças (com o de fábrica a lista viria sempre vazia).
function fxFiltrar(mudanca){
 fxF={...fxF,...mudanca};
 if(fxF.conta&&!fxContasDoFiltro().some(c=>c.id===fxF.conta))fxF.conta='';
 if('acao' in mudanca&&fxF.acao==='desliga'&&fxF.pecas)fxF.pecas='';
 fxPagina=1;fxCarregarAnuncios();
}
function fxLimparFiltros(){fxBusca='';fxF={...FX_FILTRO_PADRAO};fxPagina=1;fxCarregarAnuncios();}
// A aba à vista: a primeira leitura e o relógio de 60 s (não roda com ação em andamento nem escondida).
function fxAnunciosEnsure(){
 if(!fxPedida){fxPedida=true;fxCarregarTudo();fxRetomarEmergencia();}
 if(!fxTimer)fxTimer=setInterval(()=>{
  if(!flexOnTab()||flexSubDe()!=='anuncios'){clearInterval(fxTimer);fxTimer=null;return;}
  if(typeof document!=='undefined'&&document.visibilityState&&document.visibilityState!=='visible')return;
  if(fxLoading||fxAprovando.size||fxLote||fxSincronizando||fxLocalForm||fxAjusteForm||fxMenu||document.getElementById('fx-confirma'))return;
  fxCarregarAnuncios();
 },60000);
}

// ─── Anúncios Flex: as contas ────────────────────────────────────────────────────────────────────
const fxContasPermitidas=()=>new Set(fxContas().filter(c=>c.existe).map(c=>c.id));
// A plataforma diz que NÃO pode ter Flex, ou a saída do Flex é fora da cidade do local: ninguém aprova lá.
const fxContasSemFlex=()=>new Set(fxContas().filter(c=>c.flex_ativo===false||(c.flex_ativo===true&&c.flex_origem_ok===false)).map(c=>c.id));
// Conta pronta = o robô mexe nela: liberada, com Flex conferido e (ML) a saída na cidade do local.
const fxContasProntas=()=>new Set(fxContas().filter(c=>c.existe&&c.flex_ativo===true&&c.flex_origem_ok!==false).map(c=>c.id));
const fxContaPronta=a=>fxContasProntas().has(a.integration_id);
const fxCep=ceps=>(ceps||'').split(',').filter(Boolean).map(c=>c.length===8?`${c.slice(0,5)}-${c.slice(5)}`:c).join(', ');
function fxFlexDaConta(c){
 const loja=c.plataforma==='shopee',cidade=fxCidade(c.id);
 if(c.flex_ativo===true&&c.flex_origem_ok===false)return {texto:c.flex_origem_cidade?`Flex ativo, mas a saída é em ${c.flex_origem_cidade}${c.flex_origem_cep?` (CEP ${fxCep(c.flex_origem_cep)})`:''} — fora de ${cidade}`:'Flex ativo, mas ainda não deu para ler de onde ele sai',
  title:(c.flex_origem_cidade?`O motoboy do Flex sai de ${cidade}: troque o endereço do Flex desta conta no painel do Mercado Livre (ou o local de saída, acima).`:'O sistema lê de novo na próxima rodada.')+` Até lá o sistema não mexe nos anúncios dela. Conferido ${fxDesde(c.flex_lido_em)}.`};
 if(c.flex_ativo===true)return {texto:loja?'Entrega Direta ligada na conta':c.flex_origem_ok===true?`Flex ativo na conta · saída em ${c.flex_origem_cidade||cidade}`:'Flex ativo na conta',title:`Conferido ${fxDesde(c.flex_lido_em)}.`};
 if(c.flex_ativo===false)return {texto:loja?'Entrega Direta desligada na conta':`sem Flex no ML (${c.flex_status||'?'})`,title:(c.flex_motivo||'')+(loja?' Ligue no Seller Center primeiro.':' Enquanto isso o sistema não mexe nos anúncios dela.')};
 return {texto:c.flex_erro?'Flex da conta não conferido (erro)':'Flex da conta ainda não conferido',title:c.flex_erro||'O sistema confere na próxima rodada. Até lá não mexe nos anúncios dela.'};
}
function fxDescoberta(c){
 if(!c.descoberta_em||c.descoberta_total===null||c.descoberta_total===undefined)return '';
 return `${c.descoberta_total} anúncio(s) na conta${c.descoberta_novos?`, ${c.descoberta_novos} fora do DaVinci (o sistema desliga)`:''} — lidos ${fxDesde(c.descoberta_em)}${c.descoberta_ok===false?' (leitura incompleta)':''}`;
}
const FX_SEM_FLEX={out:'saiu do Flex',pending:'aguardando o ML',sem_assinatura:'nunca teve Flex',http_404:'nunca teve Flex',http_403:'sem acesso'};
// Cada conta UMA vez, no grupo da situação dela; o grupo diz o que fazer.
function fxGruposContas(){
 const cidade=fxCidade(),g={
  prontas:{chave:'prontas',titulo:'Prontas',cor:'verde',acao:`O sistema controla o Flex dos anúncios destas contas: Mercado Livre com a saída do Flex em ${cidade} e contas da Shopee com a Entrega Direta ligada.`,contas:[]},
  fora:{chave:'fora',titulo:'Saída do Flex em outra cidade',cor:'vermelho',acao:'',contas:[]},
  lendo:{chave:'lendo',titulo:'Ainda lendo de onde o Flex sai',cor:'ambar',acao:'O sistema confere de novo na próxima rodada (até 15 min).',contas:[]},
  sem_flex:{chave:'sem_flex',titulo:'Sem Flex no Mercado Livre',cor:'cinza',acao:'Se quiser Flex nelas: ative o Envios Flex no painel do Mercado Livre.',contas:[]},
  erro:{chave:'erro',titulo:'Não deu para conferir',cor:'ambar',acao:'Reconecte a conta em Integrações.',contas:[]},
  shopee:{chave:'shopee',titulo:'Contas da Shopee sem Entrega Direta',cor:'laranja',acao:'Ligue a Entrega Direta na conta, no Seller Center, e clique em Sincronizar Flex.',contas:[]},
 };
 for(const c of fxContas()){
  if(!c.existe)continue;
  const nome=c.nome||String(c.id).slice(0,8),title=[fxFlexDaConta(c).title,fxDescoberta(c)].filter(Boolean).join(' · '),item=detalhe=>({id:c.id,nome,detalhe,title});
  if(c.plataforma==='shopee'){if(c.flex_ativo===true)g.prontas.contas.push(item('Shopee · Entrega Direta ligada'));else g.shopee.contas.push(item(c.flex_ativo===false?'desligada':'não conferida'));}
  else if(c.flex_ativo===null||c.flex_ativo===undefined)g.erro.contas.push(item(c.flex_erro?'erro na conferência':'ainda não conferida'));
  else if(c.flex_ativo===false)g.sem_flex.contas.push(item(FX_SEM_FLEX[c.flex_status||'']||c.flex_status||''));
  else if(c.flex_origem_ok===false&&c.flex_origem_cidade)g.fora.contas.push(item(`sai de ${c.flex_origem_cidade}`));
  else if(c.flex_origem_ok===false)g.lendo.contas.push(item(''));
  else g.prontas.contas.push(item(`Mercado Livre · saída em ${c.flex_origem_cidade||fxCidade(c.id)}`));
 }
 g.fora.acao=`Troque o endereço do Flex para ${fxCidades(g.fora.contas)} no painel do Mercado Livre e clique em Sincronizar Flex.`;
 // Prontas sempre aparece (mesmo com 0: é a meta); os outros, só com conta.
 return Object.values(g).filter(x=>x.chave==='prontas'||x.contas.length);
}
function fxMotivoConta(a){
 const c=fxContas().find(x=>x.id===a.integration_id);
 if(!c||!c.existe)return 'conta fora das liberadas';
 if(c.plataforma==='shopee')return c.flex_ativo===false?'conta sem Entrega Direta':'conta ainda não conferida';
 if(c.flex_ativo===false)return 'conta sem Flex no ML';
 if(c.flex_ativo===null||c.flex_ativo===undefined)return 'conta ainda não conferida';
 if(c.flex_origem_ok===false)return c.flex_origem_cidade?`conta sai de ${c.flex_origem_cidade}`:'lendo de onde sai o Flex';
 return 'conta não pronta';
}

// ─── Anúncios Flex: cada linha ───────────────────────────────────────────────────────────────────
const FX_DESEJADO={ligado:['Pode ter Flex','verde'],desligado:['Flex desligado','cinza'],inelegivel:['Não pode ter Flex','vermelho']};
const FX_STATUS_ANUNCIO={paused:'pausado',under_review:'em revisão',inactive:'inativo',closed:'encerrado'};
const FX_CONFIRMANDO='A Shopee aceitou — esperando ela mostrar a mudança (o sistema confere na próxima leitura, até 15 min).';
const FX_GTIN='A Shopee pede o código de barras (GTIN/EAN) deste anúncio para mudar o envio. O sistema preenche sozinho com o código que o mesmo celular usa nas outras contas; o que ele não achar fica para preencher no Seller Center (depois, Tentar novamente).';
const fxObservado=a=>a.observado==='ligado'?'Flex ligado':a.observado==='desligado'?'Flex desligado':'Ainda não conferido';
// Plataforma diferente do que a regra quer: é o que o motor corrige (desligar sozinho; ligar só com aprovação).
const fxDivergente=a=>!!a.observado&&(a.observado==='ligado')!==(a.desejado==='ligado');
function fxSaldoCor(a){
 if(a.saldo_sp===null||a.saldo_sp===undefined)return 'cinza';
 if(a.saldo_sp<=0||(fxCfg&&a.saldo_sp<fxCfg.n_desliga))return 'vermelho';
 if(fxCfg&&a.saldo_sp<fxCfg.n_liga)return 'ambar';
 return 'verde';
}
const fxFamilias=a=>(a.familias||'').split(',').map(f=>f.trim()).filter(Boolean).join(', ')||'—';
function fxLink(a){
 const id=String(a.external_id||'').trim();
 if(a.plataforma==='shopee'){const loja=fxContas().find(c=>c.id===a.integration_id)?.loja_id;return loja&&/^\d+$/.test(id)&&/^\d+$/.test(String(loja))?`https://shopee.com.br/product/${loja}/${id}`:null;}
 if(a.plataforma!=='ml')return null;
 const m=/^MLB(\d+)$/i.exec(id);return m?`https://produto.mercadolivre.com.br/MLB-${m[1]}`:null;
}
// Aprovado, mas ainda não ligou: o botão vira "Tentar novamente".
const fxAprovadoSemLigar=a=>!!a.aprovado_em&&a.desejado==='ligado'&&a.observado!=='ligado';
// A Shopee aceitou e ainda não mostra a mudança (leva minutos): não é erro.
const fxShopeeConfirmando=a=>(a?.ultimo_erro||'').includes('esperando ela mostrar');
const fxEmPromocao=a=>{const r=a?.recusa||'';return r.includes('em promoção')||r.includes('has promotion');};
const fxShopeeSoLeitura=a=>a.plataforma==='shopee'&&(a.motivo||'').startsWith('Shopee só leitura');
function fxPodeAprovar(a){
 return fxPodeAgir()&&!fxModoDesligado()&&fxContasPermitidas().has(a.integration_id)&&!fxContasSemFlex().has(a.integration_id)
  &&!(a.plataforma==='shopee'&&!fxCfg?.shopee_escrita)
  &&(a.aguardando_aprovacao||!!a.recusa||(fxAprovadoSemLigar(a)&&!!fxCfg?.pode_escrever&&!fxShopeeConfirmando(a)));
}
// Só o Flex que o sistema controla: ligado na plataforma, conta pronta, piloto/ativo.
function fxPodeDesligar(a){
 return fxPodeAgir()&&!!fxCfg?.pode_escrever&&fxContasPermitidas().has(a.integration_id)&&fxContaPronta(a)
  &&!(a.plataforma==='shopee'&&!fxCfg?.shopee_escrita)&&a.observado==='ligado';
}
const fxTentarNovamente=a=>!!a.recusa||fxAprovadoSemLigar(a);
const fxStatusAnuncio=a=>a.status_anuncio?FX_STATUS_ANUNCIO[a.status_anuncio]||null:null;
const fxFaltaGtin=a=>/\bGTIN\b/i.test(a?.ultimo_erro||'');
function fxGtinTexto(a){const resto=(a?.ultimo_erro||'').split(' — ').slice(1).join(' — ').trim();return resto?`${FX_GTIN} ${resto.charAt(0).toUpperCase()}${resto.slice(1)}.`:FX_GTIN;}
const fxPorQue=a=>fxFaltaGtin(a)?fxGtinTexto(a):a.motivo_claro||a.motivo||'—';
// A recusa em linha própria, menos quando o motivo já é ela; o "último erro" que só repete a recusa some.
const fxRecusaAparte=a=>!!a.recusa&&!(a.motivo||'').startsWith('a plataforma recusou ligar');
const fxErroAparte=a=>!!a.ultimo_erro&&!fxFaltaGtin(a)&&!(a.recusa&&a.ultimo_erro===`ligar: ${a.recusa}`);
function fxQuer(a){
 const n=fxCfg?.n_liga??3,temPeca=(a.saldo_sp??-1)>=n,pronta=fxContaPronta(a),[t,c]=FX_DESEJADO[a.desejado]||[a.desejado,'cinza'];
 if(temPeca&&(!pronta||fxShopeeSoLeitura(a)))return {texto:'Pode ter Flex',cor:'verde',apagado:!pronta,title:pronta?'Tem peça para ter Flex — ligar é à mão no Seller Center':`Tem peça para ter Flex quando a conta ficar pronta (${fxMotivoConta(a)})`};
 if(temPeca&&fxEmPromocao(a))return {texto:'Pode ter Flex',cor:'verde',title:'Pode ter Flex — a Shopee só recusou por causa da promoção: tire o anúncio da promoção no Seller Center e clique em Tentar novamente.'};
 if(!pronta&&a.saldo_sp!==null&&a.saldo_sp!==undefined&&a.saldo_sp<n)return {texto:'Flex desligado',cor:'cinza',apagado:true,title:`Só ${a.saldo_sp} peça(s) em ${fxCidade(a.integration_id)} — precisa de ${n} para ligar (e a conta ainda não está pronta: ${fxMotivoConta(a)})`};
 return {texto:t,cor:c,title:a.motivo_claro||a.motivo||''};
}
// A coluna Ação: o botão, uma etiqueta ou um texto.
function fxAcao(a){
 if(fxPodeAprovar(a))return {tipo:'aprovar'};
 const n=fxCfg?.n_liga??3,nd=fxCfg?.n_desliga??1;
 if(!fxContaPronta(a))return {tipo:'texto',texto:fxMotivoConta(a),cor:'cinza',ponto:a.plataforma==='shopee'?'cinza':'ambar'};
 if(a.aguardando_aprovacao)return {tipo:'texto',texto:'esperando aprovação',cor:'ambar'};
 if(fxShopeeConfirmando(a))return {tipo:'texto',texto:'Shopee confirmando',cor:'cinza'};
 if(fxAprovadoSemLigar(a))return {tipo:'texto',texto:'aprovado — falta ligar',cor:'cinza'};
 if(fxShopeeSoLeitura(a)||(a.plataforma==='shopee'&&!fxCfg?.shopee_escrita)){
  if(a.observado!=='ligado'&&(a.saldo_sp??-1)>=n)return {tipo:'texto',texto:'ligar no Seller Center',cor:'azul',forte:true};
  if(a.observado==='ligado'&&(a.saldo_sp??0)<nd)return {tipo:'texto',texto:'desligar no Seller Center',cor:'vermelho',forte:true};
 }
 if(a.observado==='ligado'&&a.desejado!=='ligado')return {tipo:'texto',texto:fxCfg?.pode_escrever?'o sistema desliga':'deveria desligar',cor:'vermelho',forte:true};
 if(a.observado&&(a.observado==='ligado')===(a.desejado==='ligado')){const ligado=a.observado==='ligado';return {tipo:'chip',texto:ligado?'Ativado':'Desativado',cor:ligado?'verde':'cinza',title:ligado?'O Flex está ligado na plataforma, como o sistema quer.':'O Flex está desligado na plataforma, como o sistema quer.'};}
 if(!a.observado)return {tipo:'texto',texto:'ainda não conferido',cor:'cinza'};
 return {tipo:'texto',texto:'—',cor:'cinza'};
}
// O mesmo quadradinho marca quem dá para ligar (tem Aprovar) e quem dá para desligar; cada botão usa os seus.
const fxMarcaveis=()=>fxItens.filter(a=>fxPodeAprovar(a)||fxPodeDesligar(a));
const fxMarcadosValidos=()=>fxMarcaveis().filter(a=>fxMarcados.has(fxChave(a)));
const fxParaLigar=()=>fxMarcadosValidos().filter(fxPodeAprovar);
const fxParaDesligar=()=>fxMarcadosValidos().filter(fxPodeDesligar);

// ─── Anúncios Flex: cartões, "Onde agir hoje", regras ────────────────────────────────────────────
// Os cartões são ATALHOS dos menus: o cartão marca o menu certo; clicar de novo volta.
function fxCartaoAtivo(){
 if(fxF.quer)return null;
 const a=fxF.acao,p=fxF.pecas;
 if(a==='aprovar')return 'aguardando';if(a==='desliga')return 'desligar';if(a==='conta_nao_pronta'&&p==='com')return 'nao_pronta';
 if(!a&&p==='flex')return 'flex';if(!a&&p==='com')return 'com';
 return null;
}
function fxCartoes(){
 const r=fxResumo;
 return [
  {k:'com',label:`Com peça em ${fxCidade()}`,n:r.com_peca??0,cor:'',dica:`anúncios cujo produto tem peça livre no estoque .${fxLoteLocal()}`},
  {k:'flex',label:`Dá para ter Flex (${fxCfg?.n_liga??3}+ peças)`,n:r.da_para_ter??0,cor:'verde',dica:'com peça suficiente para ligar o Flex'},
  {k:'aguardando',label:'Esperando aprovação',n:r.aguardando||0,cor:'ambar',dica:'o sistema quer ligar e espera você aprovar'},
  {k:'desligar',label:'Ligados sem peça',n:r.desligar||0,cor:'vermelho',dica:'Flex ligado, mas a regra quer desligado'},
  {k:'nao_pronta',label:'Conta não pronta',n:r.conta_nao_pronta??0,cor:'ambar',dica:'tem peça, mas a conta ainda não está pronta para o Flex'},
 ];
}
function fxClicarCartao(k){
 const voltar=fxCartaoAtivo()===k&&k!=='com';
 fxF={...fxF,quer:'',acao:'',pecas:'com'};
 if(!voltar){if(k==='flex')fxF.pecas='flex';else if(k==='aguardando')fxF.acao='aprovar';else if(k==='desligar'){fxF.acao='desliga';fxF.pecas='';}else if(k==='nao_pronta')fxF.acao='conta_nao_pronta';}
 fxPagina=1;fxCarregarAnuncios();
}
// O que depende de uma pessoa agora. `cartao`: o Ver filtra a lista; `grupo`: abre o grupo no quadro Contas.
function fxAgir(){
 const out=[],r=fxResumo,grupos=fxGruposContas();
 if(r.aguardando)out.push({chave:'aguardando',cor:'ambar',titulo:`Esperando sua aprovação · ${r.aguardando}`,detalhe:'o sistema quer ligar o Flex',cartao:'aguardando'});
 if(r.desligar)out.push({chave:'desligar',cor:'vermelho',titulo:`Ligados sem peça · ${r.desligar}`,detalhe:fxCfg?.pode_escrever?'o sistema desliga sozinho':'desligar (o sistema está só observando)',cartao:'desligar'});
 const fora=grupos.find(g=>g.chave==='fora')?.contas||[];
 if(fora.length)out.push({chave:'fora',cor:'ambar',titulo:`${fora.length} conta(s) do ML saem de outra cidade`,detalhe:`trocar a saída do Flex para ${fxCidades(fora)} no painel do ML`,grupo:'fora'});
 const shopee=grupos.find(g=>g.chave==='shopee')?.contas||[];
 if(shopee.length)out.push({chave:'shopee',cor:'cinza',titulo:`${shopee.length} conta(s) Shopee sem Entrega Direta`,detalhe:'ligar no Seller Center e clicar Sincronizar Flex',grupo:'shopee'});
 if(r.sem_controle){
  const cidades=[...new Set(fxContas().filter(c=>c.existe&&c.plataforma==='ml'&&c.flex_ativo===true&&c.flex_origem_ok===false&&c.flex_origem_cidade).flatMap(c=>c.flex_origem_cidade.split(',').map(x=>x.trim()).filter(Boolean)))];
  out.push({chave:'sem_controle',cor:'cinza',titulo:cidades.length?`${qty(r.sem_controle)} anúncios com Flex saindo de ${fxNomes(cidades)}`:`${qty(r.sem_controle)} anúncios com Flex em conta não pronta`,detalhe:'o sistema não mexe neles — desligar é pelo painel da plataforma'});
 }
 return out;
}
function fxAbrirGrupo(chave){
 fxGruposAbertos.add(chave);fxGrupoDestaque=chave;
 if(fxDestaqueTimer)clearTimeout(fxDestaqueTimer);
 fxDestaqueTimer=setTimeout(()=>{fxGrupoDestaque='';if(flexOnTab())fxRender();},2500);
 fxRender();document.querySelector(`[data-fx-grupo="${chave}"]`)?.scrollIntoView({behavior:'smooth',block:'center'});
}
const FX_MODO={desligado:['Desligado','cinza'],observar:['Só observando','ambar'],piloto:['Piloto','azul'],ativo:['Ativo','verde']};
const FX_MODOS_OPCOES=[['desligado','Desligado — não confere nem mexe'],['observar','Só observando — confere e mostra, não mexe'],['piloto','Piloto — desliga sozinho, liga com aprovação'],['ativo','Ativo — igual ao piloto']];
// As regras em tópicos: [antes, forte, resto].
function fxRegras(){
 const c=fxCfg;if(!c)return [];
 const pecas=n=>n===1?'1 peça':`${n} peças`,cidade=fxCidade(),lote=fxLoteLocal();
 const meio=Array.from({length:Math.max(0,c.n_liga-c.n_desliga)},(_,i)=>c.n_desliga+i);
 const meioTxt=meio.length===1?pecas(meio[0]):meio.length===2?`${meio[0]} ou ${meio[1]} peças`:`${meio[0]} a ${meio[meio.length-1]} peças`;
 const out=[['','Liga',` com ${pecas(c.n_liga)} ou mais livres em ${cidade} (estoque .${lote}) — depois que você aprova.`],
  ['','Desliga sozinho',` quando fica com menos de ${pecas(c.n_desliga)}${c.n_desliga===1?' (acabou a peça)':''}${c.pode_escrever?'':' — no Piloto ou Ativo'}.`]];
 if(meio.length&&meio[0]>0)out.push(['Com ',meioTxt,': fica como está (não liga nem desliga).']);
 if(c.pode_escrever)out.push(['Para desligar antes: marque e clique em ','Desligar selecionados',' — o anúncio só volta a ligar se alguém aprovar de novo.']);
 out.push(['Só nas ','contas prontas',`: Shopee com a Entrega Direta ligada na conta; Mercado Livre com a saída do Flex em ${cidade}.`]);
 out.push(c.shopee_escrita?['','Shopee em promoção',' não deixa mudar o envio: tire o anúncio da promoção e aprove de novo.']:['Na ','Shopee',' o sistema só confere: ligar e desligar é à mão no Seller Center.']);
 out.push(['',c.kits?'Kits entram':'Kits não entram',(c.kits?` só com tudo no .${lote} (vale o kit .${lote} do Bling, com o estoque da peça mais escassa)`:'')+(c.max_anuncios_por_familia>0?`. No máximo ${c.max_anuncios_por_familia} anúncio(s) com Flex por família.`:'. Sem limite de anúncios por família.')]);
 out.push(['Confere sozinho a cada ',`${c.intervalo_min} min`,` (ou no Sincronizar Flex)${c.pode_escrever?`, desligando o que for preciso e ligando até ${c.teto_escritas_por_rodada} anúncios por vez`:''}.`]);
 return out;
}
function fxVazio(){
 const conta=fxF.conta?fxContasDoFiltro().find(c=>c.id===fxF.conta):null;
 const escopo=conta?`da conta ${(conta.nome||'').trim()}`:fxF.plataforma==='ml'?'do Mercado Livre':fxF.plataforma==='shopee'?'da Shopee':'';
 const verTodos=!!fxF.pecas&&fxResumo.avaliados>0&&!(fxResumo.com_peca??0);
 if(fxResumo.avaliados===0)return {texto:escopo?`Nenhum anúncio ${escopo} no Flex.`:'Nenhum anúncio avaliado ainda.',verTodos:false};
 if(verTodos){
  if(!escopo)return {texto:`Nenhum anúncio com peça em ${fxCidade()} ainda — o sistema calcula as peças na próxima conferência (até ${fxCfg?.intervalo_min??15} min).`,verTodos};
  const nomes=conta?[(conta.nome||'').trim()]:fxContasDoFiltro().map(c=>(c.nome||String(c.id).slice(0,8)).trim());
  return {texto:`Nenhum anúncio ${escopo} com peça em ${fxCidade()}: ${nomes.length===1?`a conta ${nomes[0]} não tem`:`as contas ${fxNomes(nomes)} não têm`} anúncio de produto com peça no .${fxLoteLocal()}.`,verTodos};
 }
 return {texto:'Nenhum anúncio com esses filtros.',verTodos:false};
}

// ─── Anúncios Flex: ações ────────────────────────────────────────────────────────────────────────
const FX_MOTIVO_SERVIDOR={'flex_modo=desligado':'O Flex automático está desligado — não há o que conferir.','nenhuma conta em flex_contas':'Nenhuma conta está liberada para o Flex automático.','nenhuma conta permitida ativa (ML/Shopee)':'Nenhuma das contas liberadas está ativa no DaVinci.','já há uma rodada pedida neste minuto':'Já foi pedida uma conferência neste minuto — aguarde.'};
const FX_ERRO_APROVAR={flex_desligado:'O Flex automático está desligado.',conta_nao_permitida:'Esta conta não está liberada para o Flex automático.',nao_avaliado:'O sistema ainda não conferiu este anúncio.',nao_elegivel:'Este anúncio não pode ligar o Flex agora.',conta_sem_flex:'Esta conta não tem o Flex ativo na plataforma.',conta_fora_da_origem:'A saída do Flex desta conta não é na cidade do local de saída — troque o endereço do Flex no painel do Mercado Livre primeiro.',shopee_so_leitura:'Na Shopee o sistema só confere: ligue a Entrega Direta à mão no Seller Center.'};
const FX_ERRO_DESLIGAR={nao_escreve:'O sistema está só observando: não mexe nas plataformas.',conta_nao_permitida:'Conta fora das liberadas para o Flex.',conta_nao_pronta:'A conta não está pronta (o sistema não mexe nela): desligue pelo painel da plataforma.',nao_avaliado:'O sistema ainda não conferiu o anúncio.',shopee_so_leitura:'Na Shopee o sistema só confere: desligue à mão no Seller Center.',sem_acesso:'Não deu para acessar a conta na plataforma (reconecte em Integrações).',fora_do_escopo:'A conta não é da sua equipe.'};
const FX_ERRO_LOCAL={so_admin:'Só um admin troca o local de saída do Flex.',cidade_vazia:'Informe a cidade de onde o motoboy sai.',cidade_longa:'Nome de cidade comprido demais.',cidade_invalida:'Digite só o nome da cidade, como o Mercado Livre mostra (sem vírgula).',lote_invalido:'Escolha um dos lotes da lista.',formulario:'Confira a cidade e o estoque (lote).',local_mudou:'Outra pessoa trocou o local agora há pouco — a tela foi atualizada, confira e tente de novo.'};
const FX_ERRO_AJUSTES={so_admin:'Só um admin (ou o gerente) troca as chaves do Flex.',ajuste_mudou:'Alguém trocou essas chaves agora há pouco — confira e tente de novo.',conta_invalida:'Só entra no Flex conta do Mercado Livre ou da Shopee que esteja ativa.'};
const fxDepois=(ms,fn)=>fxRecargas.push(setTimeout(()=>{if(flexOnTab()&&flexSubDe()==='anuncios')fn();},ms));
function fxTrocarLinha(k,estado){if(!estado)return;const i=fxItens.findIndex(x=>fxChave(x)===k);if(i>=0)fxItens.splice(i,1,estado);}
async function fxSincronizar(){
 if(!fxPodeAgir()||fxSincronizando||fxModoDesligado())return;
 fxSincronizando=true;fxRender();
 try{
  const r=await fxApi('/api/flex/sincronizar',{method:'POST'});
  if(r?.enfileirado){
   fxAviso('Conferência pedida',r.modo==='observar'?'O sistema vai conferir os anúncios agora (só observando: nada muda nas plataformas). A lista atualiza sozinha.':'O sistema vai conferir os anúncios agora e aplicar o que a regra pede. A lista atualiza sozinha.');
   // A rodada roda no servidor (pode levar minutos): relê algumas vezes.
   for(const ms of [15000,45000,120000])fxDepois(ms,fxCarregarTudo);
  }else fxAviso('Nada foi pedido',FX_MOTIVO_SERVIDOR[r?.motivo]||r?.motivo||'',true);
 }catch(e){fxAviso('Não foi possível pedir a conferência',fxErroTexto(e),true);}
 finally{fxSincronizando=false;if(flexOnTab())fxRender();}
}
async function fxAprovar(k){
 const a=fxItens.find(x=>fxChave(x)===k);if(!a||!fxPodeAprovar(a)||fxAprovando.has(k))return;
 const conta=a.conta||'conta',escreve=!!fxCfg?.pode_escrever;
 const ok=await fxConfirmar(a.recusa?'Tentar ligar o Flex de novo?':'Ligar o Flex neste anúncio?',[
  `Anúncio ${a.external_id} (${conta}).`,
  a.recusa?`A plataforma recusou antes: ${a.recusa}`:`Peças livres em ${fxCidade(a.integration_id)} (.${fxLoteLocal(a.integration_id)}): ${a.saldo_sp??'—'}.`,
  escreve?'O sistema confere o anúncio e o saldo no Bling e liga em seguida. Se ele estiver no meio de uma conferência, a ligação entra na fila e sai em 1–2 minutos.':'Modo "só observando": a aprovação fica registrada, mas nada muda na plataforma.',
 ],a.recusa||fxAprovadoSemLigar(a)?'Tentar novamente':'Ligar o Flex');
 if(!ok)return;
 fxAprovando.add(k);fxRender();
 try{
  const r=await fxApi(`/api/flex/anuncios/${a.integration_id}/${encodeURIComponent(a.external_id)}/aprovar`,{method:'POST'});
  fxTrocarLinha(k,r?.estado);
  if(r?.aplicado)fxAviso('Flex ligado',`Anúncio ${a.external_id}.`);
  else if(r?.estado?.observado==='ligado')fxAviso('O Flex já estava ligado',`Anúncio ${a.external_id}: nada a fazer.`);
  else if(r?.na_fila){fxAviso('Aprovado — na fila para ligar','O sistema estava no meio de uma conferência: a ligação entrou na fila e sai em 1–2 minutos. A lista atualiza sozinha.');for(const ms of [45000,120000])fxDepois(ms,fxCarregarAnuncios);}
  else if(r?.modo==='piloto'||r?.modo==='ativo')fxAviso('Aprovado, mas ainda não ligou',(fxFaltaGtin(r.estado)?fxGtinTexto(r.estado):r.estado?.ultimo_erro)||r.estado?.motivo_claro||'Veja o motivo na linha do anúncio. A aprovação continua valendo: o sistema tenta de novo na próxima conferência, ou clique em "Tentar novamente".',true);
  else fxAviso('Aprovação registrada','Só observando: nada mudou na plataforma.');
 }catch(e){fxAviso('Não foi possível aprovar',[FX_ERRO_APROVAR[fxCodigo(e)]||fxCodigo(e)||fxErroTexto(e),FX_ERRO_APROVAR[fxCodigo(e)]?fxDetalhe(e):''],true);}
 finally{fxAprovando.delete(k);fxCarregarAnuncios();}
}
// Vários de uma vez: um por um, o mesmo caminho do botão da linha, com o andamento no próprio botão.
async function fxLigarSelecionados(){
 const lista=fxParaLigar();if(!lista.length||fxLote)return;
 const ok=await fxConfirmar(`Ligar o Flex em ${lista.length} anúncio(s)?`,[fxCfg?.pode_escrever?'O sistema confere cada anúncio e o saldo no Bling e liga um por um. Anúncio em promoção a Shopee não deixa: ele fica marcado com o nome da promoção.':'Modo "só observando": as aprovações ficam registradas, mas nada muda na plataforma.'],'Ligar selecionados');
 if(!ok)return;
 fxLote={acao:'ligar',feitos:0,total:lista.length};fxRender();
 const r={ligados:0,ja:0,fila:0,confirmando:0,promocao:0,outros:0,erros:0};
 for(const a of lista){
  const k=fxChave(a);fxAprovando.add(k);
  try{
   const resp=await fxApi(`/api/flex/anuncios/${a.integration_id}/${encodeURIComponent(a.external_id)}/aprovar`,{method:'POST'});
   fxTrocarLinha(k,resp?.estado);
   if(resp?.aplicado)r.ligados++;else if(resp?.estado?.observado==='ligado')r.ja++;else if(resp?.na_fila)r.fila++;
   else if(resp?.estado&&fxShopeeConfirmando(resp.estado))r.confirmando++;else if(fxEmPromocao(resp?.estado))r.promocao++;else r.outros++;
  }catch(_){r.erros++;}
  finally{fxAprovando.delete(k);fxLote.feitos++;if(flexOnTab())fxRender();}
 }
 fxLote=null;for(const a of lista)fxMarcados.delete(fxChave(a));
 const partes=[r.ligados&&`${r.ligados} ligado(s)`,r.ja&&`${r.ja} já estava(m) ligado(s)`,r.confirmando&&`${r.confirmando} com a Shopee confirmando (até 15 min)`,r.fila&&`${r.fila} na fila (1–2 min)`,r.promocao&&`${r.promocao} em promoção — veja o nome na linha`,r.outros&&`${r.outros} ainda não ligou — veja o motivo na linha`,r.erros&&`${r.erros} não deu para aprovar`].filter(Boolean);
 fxAviso(`Ligar selecionados: ${lista.length}`,partes,!!(r.promocao||r.outros||r.erros));
 if(r.fila)for(const ms of [45000,120000])fxDepois(ms,fxCarregarAnuncios);
 fxCarregarAnuncios();
}
async function fxDesligarSelecionados(){
 const lista=fxParaDesligar();if(!lista.length||fxLote||!fxCfg?.pode_escrever)return;
 const ok=await fxConfirmar(`Desligar o Flex em ${lista.length} anúncio(s)?`,['O sistema desliga um por um na plataforma.',`Eles NÃO voltam a ligar sozinhos: com peça em ${fxCidade()}, ficam em "Esperando aprovação" até alguém aprovar de novo.`],'Desligar selecionados');
 if(!ok)return;
 fxLote={acao:'desligar',feitos:0,total:lista.length};fxRender();
 const r={desligados:0,ja:0,confirmando:0,ocupados:0,promocao:0,outros:0,erros:0},motivos=new Set();
 for(const a of lista){
  const k=fxChave(a);fxAprovando.add(k);
  try{
   const resp=await fxApi(`/api/flex/anuncios/${a.integration_id}/${encodeURIComponent(a.external_id)}/desligar`,{method:'POST'});
   fxTrocarLinha(k,resp?.estado);
   if(resp?.resultado==='ok')r.desligados++;else if(resp?.resultado==='ja_desligado')r.ja++;else if(resp?.resultado==='ocupado')r.ocupados++;
   else if(resp?.estado&&fxShopeeConfirmando(resp.estado))r.confirmando++;else if((resp?.estado?.ultimo_erro||'').includes('em promoção'))r.promocao++;else r.outros++;
  }catch(e){r.erros++;motivos.add(fxErroTexto(e,FX_ERRO_DESLIGAR));}
  finally{fxAprovando.delete(k);fxLote.feitos++;if(flexOnTab())fxRender();}
 }
 fxLote=null;for(const a of lista)fxMarcados.delete(fxChave(a));
 const partes=[r.desligados&&`${r.desligados} desligado(s)`,r.ja&&`${r.ja} já estava(m) desligado(s)`,r.confirmando&&`${r.confirmando} com a Shopee confirmando (até 15 min)`,r.ocupados&&`${r.ocupados} o sistema estava mexendo agora — tente de novo em 1 minuto`,r.promocao&&`${r.promocao} em promoção: a Shopee não deixa mudar o envio — desligue no Seller Center`,r.outros&&`${r.outros} não desligou — veja o erro na linha`,r.erros&&`${r.erros} não deu para desligar: ${[...motivos].join(' ')}`].filter(Boolean);
 fxAviso(`Desligar selecionados: ${lista.length}`,partes,!!(r.ocupados||r.promocao||r.outros||r.erros));
 fxCarregarAnuncios();
}
// Emergência: o botão "Desligar tudo" saiu da tela em 12/11/2026; o andamento de uma pedida pela API
// continua aparecendo (consulta a cada 2 s, também depois de recarregar a página).
const fxEmergenciaAndando=()=>!!fxEmergencia&&['na_fila','rodando'].includes(fxEmergencia.status||'');
function fxAndamento(e){
 const r=e.resumo||{};if(e.status==='na_fila')return 'Na fila do servidor — começa em instantes.';
 const total=Math.min(r.alvos||0,3000);
 return `${e.escreve?'Desligando':'Simulando'}: ${r.processados||0} de ${total||'…'} anúncio(s)`+(e.escreve?` · ${r.desligados||0} desligados`:'')+(r.falhas?` · ${r.falhas} falhas`:'')+(r.ocupados?` · ${r.ocupados} ocupados`:'');
}
function fxEmergenciaFinal(e){
 const r=e.resumo||{};
 if(e.status==='falhou'){fxAviso('A emergência parou no meio',[e.erro||'erro','Aperte de novo para continuar.'],true);return;}
 if(!e.escreve){const naoLidos=Math.max(0,(r.alvos||0)-(r.ligados_conhecidos||0));fxAviso('Simulação da emergência (nada mudou)',[`${r.ligados_conhecidos||0} anúncio(s) com Flex ligado seriam desligados.`,naoLidos?`${naoLidos} anúncio(s) ainda não conferidos também seriam desligados por segurança.`:'',r.contas_sem_flex?`${r.contas_sem_flex} conta(s) sem Flex na plataforma ficariam de fora.`:'',r.aprovacoes?`${r.aprovacoes} aprovação(ões) seriam retiradas — continuam valendo, nada foi retirado.`:'']);return;}
 const linhas=[`${r.desligados||0} anúncio(s) desligados.`,r.ja_desligados?`${r.ja_desligados} já estavam desligados.`:'',r.aprovacoes?`${r.aprovacoes} aprovação(ões) retiradas.`:'',r.falhas?`${r.falhas} falharam — veja o erro na linha do anúncio.`:'',r.ocupados?`${r.ocupados} estavam sendo mexidos pelo sistema naquele instante e NÃO foram desligados.`:'',r.sem_cliente?`${r.sem_cliente} são de conta sem acesso à plataforma: desligue à mão no painel da plataforma.`:'',r.shopee_so_leitura?`${r.shopee_so_leitura} da Shopee NÃO foram mexidos (o sistema só lê a Shopee): desligue à mão no Seller Center.`:'',r.contas_sem_flex?`${r.contas_sem_flex} conta(s) sem Flex na plataforma ficaram de fora (não há o que desligar).`:'',r.restantes?`Ainda faltam ${r.restantes}: aperte de novo para continuar.`:''];
 const parcial=r.falhas||r.restantes||r.ocupados||r.sem_cliente||r.shopee_so_leitura;
 fxAviso(parcial?'Emergência: desligamento parcial':'Emergência: Flex desligado',linhas,!!parcial);
}
async function fxAcompanharEmergencia(id){
 if(fxEmergenciaTimer)clearTimeout(fxEmergenciaTimer);
 try{
  const e=await fxApi(`/api/flex/emergencia/${id}`);fxEmergencia=e;
  if(e.status==='na_fila'||e.status==='rodando'){fxEmergenciaTimer=setTimeout(()=>fxAcompanharEmergencia(id),2000);if(flexOnTab())fxRender();return;}
  fxEmergenciaFinal(e);await fxCarregarTudo();
 }catch(_){fxEmergenciaTimer=setTimeout(()=>fxAcompanharEmergencia(id),5000);}
}
async function fxRetomarEmergencia(){
 try{const e=await fxApi('/api/flex/emergencia/ultima');if(e&&e.id&&(e.status==='na_fila'||e.status==='rodando')){fxEmergencia=e;fxAcompanharEmergencia(e.id);}}catch(_){}
}
// Local de saída do Flex (cidade + lote): só admin troca.
const fxChaveCidade=t=>String(t||'').normalize('NFD').replace(/[̀-ͯ]/g,'').toLowerCase().trim().replace(/\s*(?:[-/,(]\s*)[a-z]{2}\)?\s*$/,'').replace(/[^0-9a-z]+/g,' ').trim();
function fxSugestoesCidades(){
 const out=[],k=t=>String(t).normalize('NFD').replace(/[̀-ͯ]/g,'').toLowerCase().trim();
 for(const c of [fxLocal().cidade,...(fxCfg?.cidades_vistas||[]),'São Bernardo do Campo'])if(c&&!out.some(o=>k(o)===k(c)))out.push(c);
 return out;
}
const fxContasNaCidade=cidade=>{const alvo=fxChaveCidade(cidade);return fxContas().filter(c=>c.flex_ativo===true&&c.plataforma==='ml'&&!!c.flex_origem_cidade&&c.flex_origem_cidade.split(',').every(x=>fxChaveCidade(x)===alvo)).length;};
async function fxSalvarLocal(){
 const f=fxLocalForm;if(!f||f.salvando)return;
 const cidade=String(f.cidade||'').trim(),lote=f.lote,{cidade:antes,lote:loteAntes}=fxLocal();
 if(!cidade){fxAviso('Local de saída',FX_ERRO_LOCAL.cidade_vazia,true);return;}
 if(cidade===antes&&lote===loteAntes){fxLocalForm=null;fxRender();return;}
 const na=fxContasNaCidade(cidade);
 const ok=await fxConfirmar('Trocar o local de saída do Flex?',[`De: ${antes} (estoque .${loteAntes})`,`Para: ${cidade} (estoque .${lote})`,'O sistema passa a contar as peças desse estoque e só mexe nas contas cuja saída do Flex no Mercado Livre for nessa cidade. Os anúncios das outras contas ficam como estão.',
  na===0?`Atenção: nenhuma conta do Mercado Livre sai de "${cidade}" hoje (pela última leitura): o sistema vai parar de mexer em TODAS até o endereço do Flex delas ser essa cidade. Confira se o nome está igual ao do Mercado Livre (use uma das sugestões da lista).`:`${na} conta(s) do Mercado Livre já saem dessa cidade.`],'Trocar o local');
 if(!ok||fxLocalForm!==f)return;
 f.salvando=true;fxRender();
 try{
  const r=await fxApi('/api/flex/local',{method:'PUT',body:{cidade,lote,cidade_antes:antes,lote_antes:loteAntes}});
  fxLocalForm=null;
  fxAviso('Local de saída trocado',[`${cidade} · estoque .${lote}`,r?.ligados_fora?`${r.ligados_fora} anúncio(s) continuam com Flex ligado em contas que não saem de ${cidade}: o sistema não mexe mais neles; se precisar, desligue pelo painel da plataforma.`:''],!!r?.ligados_fora);
  flexAcesso={...flexAcesso,cidade,lote};
  await fxCarregarTudo();
 }catch(e){
  f.salvando=false;fxAviso('Local de saída',fxErroTexto(e,FX_ERRO_LOCAL),true);
  if(fxCodigo(e)==='local_mudou'){fxLocalForm=null;await fxCarregarConfig();}else fxRender();
 }
}
// Chaves do Flex: modo, escrita na Shopee, pedido no lote, kits, aprovar sozinho e as contas do robô.
const fxContasOpcoes=()=>fxCfg?.contas_opcoes||[];
const fxContasNoFlexAgora=()=>fxContasOpcoes().filter(o=>o.no_flex).map(o=>o.id);
const fxNomeOpcao=id=>{const o=fxContasOpcoes().find(x=>x.id===id);return o?`${String(o.nome).trim()} (${o.plataforma==='ml'?'ML':'Shopee'})`:String(id).slice(0,8);};
const fxSimNao=v=>v?'SIM':'NÃO';
function fxAbrirAjustes(){
 const c=fxCfg;if(!c)return;
 fxAjusteForm={modo:c.modo,shopee_escrita:!!c.shopee_escrita,pedido_no_sp:!!c.pedido_no_sp,kits:!!c.kits,aprovar_sozinho:!!c.aprovar_sozinho,contas:new Set(fxContasNoFlexAgora()),salvando:false};
 fxRender();
}
async function fxSalvarAjustes(){
 const c=fxCfg,f=fxAjusteForm;if(!c||!f||f.salvando)return;
 const cidade=fxCidade(),lote=fxLoteLocal(),mud=[],modoNome=m=>FX_MODO[m]?.[0]||m;
 if(f.modo!==c.modo)mud.push(`Modo: ${modoNome(c.modo)} → ${modoNome(f.modo)}`);
 if(f.shopee_escrita!==!!c.shopee_escrita)mud.push(`DaVinci liga/desliga na Shopee: ${fxSimNao(c.shopee_escrita)} → ${fxSimNao(f.shopee_escrita)}`);
 if(f.pedido_no_sp!==!!c.pedido_no_sp)mud.push(`Pedido Flex vai para o .${lote}: ${fxSimNao(c.pedido_no_sp)} → ${fxSimNao(f.pedido_no_sp)}`);
 if(f.kits!==!!c.kits)mud.push(`Kits entram: ${fxSimNao(!!c.kits)} → ${fxSimNao(f.kits)}`);
 if(f.aprovar_sozinho!==!!c.aprovar_sozinho)mud.push(`Aprovar sozinho: ${fxSimNao(!!c.aprovar_sozinho)} → ${fxSimNao(f.aprovar_sozinho)}`);
 const agora=fxContasNoFlexAgora(),antes=new Set(agora),marcadas=fxContasOpcoes().map(o=>o.id).filter(id=>f.contas.has(id));
 const entram=marcadas.filter(id=>!antes.has(id)),saem=agora.filter(id=>!f.contas.has(id));
 if(entram.length)mud.push(`Conta(s) que entram no Flex: ${entram.map(fxNomeOpcao).join(', ')}`);
 if(saem.length)mud.push(`Conta(s) que saem do Flex: ${saem.map(fxNomeOpcao).join(', ')}`);
 if(!mud.length){fxAjusteForm=null;fxRender();return;}
 const avisos=[],escreve=f.modo==='piloto'||f.modo==='ativo';
 if(escreve)avisos.push(`Em ${f.modo}, o sistema DESLIGA sozinho o Flex dos anúncios sem peça em ${cidade} (nas contas prontas). ${f.aprovar_sozinho?'Com "Aprovar sozinho", ele também LIGA sozinho os que passarem em tudo.':'Ligar continua pedindo aprovação.'}`);
 if(f.shopee_escrita&&escreve)avisos.push('Na Shopee o sistema passa a ligar/desligar a Entrega Direta nos anúncios. Aprove UM primeiro e confira no Seller Center se a Shopee Xpress continuou ligada.');
 if(f.pedido_no_sp)avisos.push(`O robô de prioridade passa a levar todo pedido Flex para o estoque .${lote}, e a NF automática espera o tipo de envio ser lido.`);
 if(entram.some(id=>fxContasOpcoes().find(o=>o.id===id)?.plataforma==='ml'))avisos.push(`Conta do Mercado Livre só passa a ter Flex de verdade com o Flex ativo no ML e a saída em ${cidade}. Senão ela aparece como "conta não pronta" e o sistema não mexe nela.`);
 if(saem.length)avisos.push('Tirar uma conta NÃO desliga o Flex que já está ligado nos anúncios dela — o sistema só para de mexer nela.');
 if(f.aprovar_sozinho&&!c.aprovar_sozinho)avisos.push(`Aprovar sozinho: o sistema passa a LIGAR o Flex, sem esperar ninguém, em todo anúncio (Shopee e Mercado Livre) que passar nas conferências — conta pronta, anúncio ativo, ${c.n_liga}+ peças em ${cidade} conferidas no Bling. O que uma pessoa desligou espera aprovação.`);
 if(f.kits&&!c.kits)avisos.push(`Kits entram: o anúncio de kit (celular + fone, relógio…) passa a valer pelo kit .${lote} do Bling, que tem o estoque da peça mais escassa — sem o kit .${lote} cadastrado, não liga.`);
 const ok=await fxConfirmar('Trocar as chaves do Flex?',[...mud.map(m=>`• ${m}`),...avisos,`Vale na próxima conferência (até ${c.intervalo_min} min) ou ao clicar em Sincronizar Flex.`],'Trocar as chaves');
 if(!ok||fxAjusteForm!==f)return;
 f.salvando=true;fxRender();
 try{
  await fxApi('/api/flex/ajustes',{method:'PUT',body:{modo:f.modo,shopee_escrita:f.shopee_escrita,pedido_no_sp:f.pedido_no_sp,kits:f.kits,aprovar_sozinho:f.aprovar_sozinho,modo_antes:c.modo,shopee_escrita_antes:!!c.shopee_escrita,pedido_no_sp_antes:!!c.pedido_no_sp,kits_antes:!!c.kits,aprovar_sozinho_antes:!!c.aprovar_sozinho,
   // Só manda as contas quando a tela tem a lista (quem pode trocar).
   ...(fxContasOpcoes().length?{contas:marcadas,contas_antes:agora}:{})}});
  fxAjusteForm=null;fxAviso('Chaves do Flex trocadas',mud);await fxCarregarTudo();
 }catch(e){
  f.salvando=false;fxAviso('Chaves do Flex',fxErroTexto(e,FX_ERRO_AJUSTES),true);
  if(fxCodigo(e)==='ajuste_mudou'){fxAjusteForm=null;await fxCarregarConfig();}else fxRender();
 }
}

// ─── Anúncios Flex: desenho ──────────────────────────────────────────────────────────────────────
const fxTip=t=>t?` title="${esc(t)}"`:'';
const FX_ICONE_ABRIR=lucide(12,'<path d="M15 3h6v6"/><path d="M10 14 21 3"/><path d="M18 13v6a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h6"/>');
const fxChip=(texto,cor,{title='',apagado=false}={})=>`<span class="fx-chip fx-${cor}${apagado?' is-apagado':''}"${fxTip(title)}>${esc(texto)}</span>`;
// Um menu de escolha única da barra (as opções em botões de rádio; a marcada aparece no botão).
function fxMenuUnico(key,label,opcoes,valor,{sempre=false,title=''}={}){
 const open=fxMenu===key,atual=opcoes.find(([v])=>v===valor),on=sempre?valor!==opcoes[0][0]:!!valor;
 const texto=on||sempre?`${label}: ${atual?atual[2]||atual[1]:valor}`:label;
 const menu=open?`<div class="catalog-bar-menu lst-menu fx-menu" data-fx-menu-box="${key}" role="radiogroup" aria-label="${esc(label)}"><div class="catalog-bar-options">${opcoes.map(([v,t])=>`<label><input type="radio" name="fx-${key}" data-fx-opcao="${key}" value="${esc(v)}" ${v===valor?'checked':''}>${esc(t)}</label>`).join('')}</div></div>`:'';
 return `<div class="catalog-bar-filter" data-fx-menu-wrap><button type="button" class="catalog-bar-button${on?' is-filtered':''}" data-fx-menu="${key}" data-fx-focus="menu-${key}" aria-haspopup="true" aria-expanded="${open}"${fxTip(title)}>${esc(texto)}${catalogBarIcons.down}</button>${menu}</div>`;
}
function fxBarra(){
 const cidade=fxCidade(),ligar=fxParaLigar().length,desligar=fxParaDesligar().length,age=fxPodeAgir(),lote=fxLote;
 const contas=[['','Todas'],...fxContasDoFiltro().map(c=>[c.id,`${(c.nome||String(c.id).slice(0,8)).trim()} · ${fxPlataforma(c.plataforma)}`,(c.nome||String(c.id).slice(0,8)).trim()])];
 const filtros=fxMenuUnico('plataforma','Plataforma',[['','Mercado Livre e Shopee'],['ml','Mercado Livre'],['shopee','Shopee']],fxF.plataforma)
  +fxMenuUnico('conta','Conta',contas,fxF.conta)
  +fxMenuUnico('pecas','Mostrar',[['com',`Com peça em ${cidade}`,'com peça'],['flex','Com peça para ter Flex','peça para Flex'],['','Todos os anúncios','todos']],fxF.pecas,{sempre:true,title:`De fábrica, só os anúncios cujo produto tem peça no estoque .${fxLoteLocal()} (${cidade})`})
  +fxMenuUnico('quer','Sistema quer',FX_QUERES,fxF.quer,{title:'O selo da coluna "Sistema quer"'})
  +fxMenuUnico('acao','Ação',FX_ACOES,fxF.acao,{title:'O que aparece na coluna "Ação"'});
 const limpar=fxFiltrosAtivos()?'<button type="button" class="lst-link fx-limpar" data-fx-limpar>limpar</button>':'';
 const sincronizar=age?`<button type="button" class="catalog-bar-button" data-fx-sincronizar ${fxSincronizando||fxModoDesligado()?'disabled':''} title="${esc(fxModoDesligado()?'O Flex automático está desligado — não há o que conferir.':`Pede ao sistema para conferir todos os anúncios e as contas agora (ele já faz isso sozinho a cada ${fxCfg?.intervalo_min??15} min).`)}">${catalogBarIcons.refresh}${fxSincronizando?'Pedindo…':'Sincronizar Flex'}</button>`:'';
 const atualizar=`<button type="button" class="catalog-bar-button catalog-bar-primary" data-fx-atualizar ${fxLoading?'disabled':''} title="Relê a lista (a tela também se atualiza sozinha a cada minuto)">${catalogBarIcons.refresh}Atualizar</button>`;
 const lotes=age?`<button type="button" class="catalog-bar-button fx-botao-ligar" data-fx-ligar ${!ligar||lote||fxModoDesligado()?'disabled':''} title="${esc(ligar?`Aprova e liga o Flex nos ${ligar} anúncio(s) marcados, um por um. Pede confirmação.`:'Marque na caixinha da primeira coluna os anúncios com Aprovar.')}">${lote?.acao==='ligar'?`Ligando ${lote.feitos} de ${lote.total}…`:`Ligar selecionados (${ligar})`}</button>`
  +`<button type="button" class="catalog-bar-button fx-botao-desligar" data-fx-desligar ${!desligar||lote||!fxCfg?.pode_escrever?'disabled':''} title="${esc(!fxCfg?.pode_escrever?'O sistema está só observando: não mexe nas plataformas.':desligar?`Desliga o Flex nos ${desligar} anúncio(s) marcados, um por um. Pede confirmação. Eles só voltam a ligar com nova aprovação.`:'Marque na caixinha da primeira coluna os anúncios com Flex ligado (Ativado).')}">${lote?.acao==='desligar'?`Desligando ${lote.feitos} de ${lote.total}…`:`Desligar selecionados (${desligar})`}</button>`:'';
 return `<form id="fx-bar" class="catalog-bar fx-bar" role="search" data-fx-bar><label class="catalog-bar-search">${catalogBarIcons.search}<input name="query" data-fx-busca data-fx-focus="busca" value="${esc(fxBusca)}" maxlength="120" placeholder="Buscar anúncio, título ou família..." aria-label="Buscar anúncio, título ou família" autocomplete="off"></label>${filtros}${limpar}${sincronizar}${atualizar}<div class="catalog-bar-end">${lotes}<span class="catalog-bar-count" data-fx-count>${qty(fxTotal)} de ${qty(fxResumo.avaliados||0)} anúncios</span></div></form>`;
}
function fxCartoesHtml(){
 const ativo=fxCartaoAtivo();
 return `<div class="fx-cartoes" data-fx-cartoes>${fxCartoes().map(k=>`<button type="button" class="fx-cartao${ativo===k.k?' is-on':''}" data-fx-cartao="${k.k}" aria-pressed="${ativo===k.k}" title="${esc(ativo===k.k&&k.k!=='com'?'tirar o filtro':`filtrar: ${k.dica}`)}"><span class="fx-cartao-nome">${esc(k.label)}</span><strong class="fx-cartao-n${k.cor?` fx-${k.cor}-texto`:''}">${qty(k.n)}</strong></button>`).join('')}</div>`;
}
function fxLinha(a){
 const k=fxChave(a),liga=fxPodeAprovar(a),desliga=fxPodeDesligar(a),marcavel=liga||desliga,marcado=marcavel&&fxMarcados.has(k),pronta=fxContaPronta(a),ocupado=fxAprovando.has(k);
 const cls=[marcado&&liga?'is-ligar':marcado&&desliga?'is-desligar':a.aguardando_aprovacao?'is-aguardando':'',pronta?'':'is-nao-pronta'].filter(Boolean).join(' ');
 const caixa=`<td class="fx-pick"><input type="checkbox" data-fx-marcar="${esc(k)}" ${marcado?'checked':''} ${!marcavel||fxLote||ocupado?'disabled':''} title="${esc(liga?'Marcar para ligar com o botão Ligar selecionados':desliga?'Marcar para desligar com o botão Desligar selecionados':'Só dá para marcar anúncio com Aprovar (para ligar) ou com o Flex ligado em conta pronta (para desligar)')}" aria-label="Marcar o anúncio ${esc(a.external_id)}"></td>`;
 const link=fxLink(a),status=fxStatusAnuncio(a);
 const anuncio=`<td class="fx-anuncio"><span class="fx-anuncio-id"><span class="pv-mono">${esc(a.external_id)}</span>${link?`<a class="fx-abrir" href="${esc(link)}" target="_blank" rel="noopener" title="${a.plataforma==='shopee'?'Abrir o anúncio na Shopee (nova guia)':'Abrir o anúncio no Mercado Livre (nova guia)'}" aria-label="Abrir o anúncio ${esc(a.external_id)} em nova guia">${FX_ICONE_ABRIR}</a>`:''}${status?`<span class="fx-selo" title="Status do anúncio na plataforma: anúncio que não está ativo não pede aprovação">${esc(status)}</span>`:''}</span>${a.titulo?`<span class="fx-titulo"${fxTip(a.titulo)}>${esc(a.titulo)}</span>`:''}</td>`;
 const quer=fxQuer(a),acao=fxAcao(a);
 let acaoHtml;
 if(acao.tipo==='aprovar'){
  const tentar=fxTentarNovamente(a);
  acaoHtml=`<button type="button" class="fx-aprovar${tentar?' is-tentar':''}" data-fx-aprovar="${esc(k)}" ${ocupado||fxLote?'disabled':''} title="${esc(a.recusa?'A plataforma recusou ligar (veja o porquê na linha). Arrumou? Tentar novamente':fxAprovadoSemLigar(a)?`Aprovado${a.aprovado_por?'':' pelo sistema'} em ${fxDataHora(a.aprovado_em)}, mas ainda não ligou: tentar novamente`:'Aprovar: ligar o Flex neste anúncio')}">${ocupado?'Aguarde…':tentar?'Tentar novamente':'Aprovar'}</button>`;
 }else if(acao.tipo==='chip')acaoHtml=fxChip(acao.texto,acao.cor,{title:acao.title});
 else acaoHtml=`<span class="fx-acao-texto fx-${acao.cor}-texto${acao.forte?' is-forte':''}">${acao.ponto?`<i class="fx-ponto fx-${acao.ponto}-fundo"></i>`:''}${esc(acao.texto)}</span>`;
 const porque=fxPorQue(a),extras=[];
 if(fxRecusaAparte(a))extras.push(`<span class="fx-extra fx-vermelho-texto"${fxTip(a.recusa)}>A plataforma recusou ligar: ${esc(a.recusa)}</span>`);
 if(a.desligado_mao_em&&a.observado!=='ligado')extras.push(`<span class="fx-extra fx-ambar-texto" data-fx-desligado-mao title="${esc(`Uma pessoa desligou o Flex deste anúncio ${a.desligado_mao_por?'no DaVinci':'no painel da plataforma'} em ${fxDataHora(a.desligado_mao_em)}. O sistema não religa sozinho: só volta com Aprovar.`)}">Desligado à mão ${esc(fxDesde(a.desligado_mao_em))} — só volta com Aprovar</span>`);
 if(fxShopeeConfirmando(a))extras.push(`<span class="fx-extra fx-cinza-texto"${fxTip(FX_CONFIRMANDO)}>${esc(FX_CONFIRMANDO)}</span>`);
 else if(fxErroAparte(a))extras.push(`<span class="fx-extra fx-vermelho-texto"${fxTip(a.ultimo_erro)}>Último erro: ${esc(a.ultimo_erro)}${a.proxima_tentativa?` · tenta de novo ${esc(fxCurto(a.proxima_tentativa))}`:a.proxima_leitura?` · confere de novo ${esc(fxCurto(a.proxima_leitura))}`:''}</span>`);
 return `<tr data-fx-row="${esc(k)}"${cls?` class="${cls}"`:''}>${caixa}<td class="fx-conta"${fxTip(a.conta)}><span class="fx-conta-nome">${esc(a.conta||'—')}</span><span class="fx-menor">${esc(fxPlataforma(a.plataforma))}</span></td>${anuncio}<td class="pv-mono fx-centro"${fxTip(fxFamilias(a))}>${esc(fxFamilias(a))}</td><td class="fx-centro fx-pecas fx-${fxSaldoCor(a)}-texto">${a.saldo_sp===null||a.saldo_sp===undefined?'—':qty(a.saldo_sp)}</td>`
  +`<td class="fx-centro"><span class="${fxDivergente(a)?'fx-ambar-texto is-forte':a.observado?'':'fx-cinza-texto'}">${fxObservado(a)}</span>${a.observado_em?`<span class="fx-menor" title="Conferido na plataforma em ${esc(fxDataHora(a.observado_em))}">${esc(fxDesde(a.observado_em))}</span>`:''}</td>`
  +`<td class="fx-centro">${fxChip(quer.texto,quer.cor,{title:quer.title,apagado:quer.apagado})}</td><td class="fx-centro fx-acao">${acaoHtml}</td><td class="fx-porque"><span class="fx-porque-texto"${fxTip(porque)}>${esc(porque)}</span>${extras.join('')}</td><td class="pv-resto" aria-hidden="true"></td></tr>`;
}
function fxTabela(){
 const cidade=fxCidade(),lote=fxLoteLocal(),marcaveis=fxMarcaveis(),validos=fxMarcadosValidos().length,todos=marcaveis.length>0&&validos===marcaveis.length;
 const head=`<th class="fx-pick"><input type="checkbox" data-fx-marcar-todos ${todos?'checked':''} ${!marcaveis.length||fxLote||!fxPodeAgir()?'disabled':''} title="${esc(marcaveis.length?`Marcar os ${marcaveis.length} anúncio(s) desta página que dá para ligar (Aprovar) ou desligar (Flex ligado)`:'Nenhum anúncio para ligar ou desligar nesta página')}" aria-label="Marcar os anúncios desta página"></th><th>Conta</th><th>Anúncio</th>`
  +`<th class="fx-centro" title="Família do produto (o código sem o lote: dg053.ci e dg053.sp são a família dg053)">Família</th><th class="fx-centro" title="${esc(`Peças do lote .${lote} (${cidade}) livres para o Flex: o estoque do .${lote} menos os pedidos Flex que ainda não saíram dele. Com mais de uma família, vale a menor.`)}">Peças</th>`
  +`<th class="fx-centro" title="O que o Mercado Livre / a Shopee mostrou na última conferência">Na plataforma</th><th class="fx-centro" title="O que a regra do sistema quer para este anúncio">Sistema quer</th><th class="fx-centro">Ação</th><th>Por quê</th><th class="pv-resto" aria-hidden="true"></th>`;
 const vazio=fxVazio();
 const body=fxItens.length?fxItens.map(fxLinha).join(''):`<tr class="fx-vazio"><td colspan="10">${fxLoading?'Carregando os anúncios…':fxErro&&!fxLido?'Não foi possível ler os anúncios agora.':`${esc(vazio.texto)}${vazio.verTodos?' <button type="button" class="lst-link" data-fx-ver-todos>ver todos os anúncios</button>':''}`}</td></tr>`;
 return `<div class="p2-frame p2-list-frame fx-frame${fxLoading&&fxItens.length?' is-loading':''}" data-fx-frame><table class="p2-grid fx-grid"><colgroup><col class="fx-col-pick"><col class="fx-col-conta"><col class="fx-col-anuncio"><col class="fx-col-familia"><col class="fx-col-pecas"><col class="fx-col-plataforma"><col class="fx-col-quer"><col class="fx-col-acao"><col class="fx-col-porque"><col class="pv-col-resto"></colgroup><thead><tr>${head}</tr></thead><tbody>${body}</tbody></table></div>`;
}
function fxRodape(){
 const paginas=Math.max(1,Math.ceil(fxTotal/FX_POR_PAGINA));
 const legenda=`Cinza = conta que ainda não está pronta para o Flex (o sistema não mexe nela). Ligar: Aprovar, ou marque vários e clique em Ligar selecionados${fxCfg?.shopee_escrita?'':' (na Shopee, à mão no Seller Center)'}. Desligar: marque os que estão com o Flex ligado e clique em Desligar selecionados.`;
 const pager=fxTotal>FX_POR_PAGINA?`<div><span>página ${fxPagina} de ${paginas}</span><button type="button" class="lst-page" data-fx-pagina="-1" ${fxPagina<=1?'disabled':''}>Anterior</button><button type="button" class="lst-page" data-fx-pagina="1" ${fxPagina>=paginas?'disabled':''}>Próxima</button></div>`:'';
 return `<div class="lst-pager fx-pager"><span class="fx-legenda">${esc(legenda)}</span>${pager}</div>`;
}
const fxCaixa=(titulo,corpo,attr='')=>`<section class="p2-frame fx-caixa" ${attr}><h3 class="fx-caixa-titulo">${titulo}</h3>${corpo}</section>`;
function fxAgirHtml(){
 const itens=fxAgir();
 return fxCaixa('Onde agir hoje',`<div class="fx-agir">${itens.length?itens.map(a=>`<div class="fx-agir-item" data-fx-agir="${a.chave}"><i class="fx-ponto fx-${a.cor}-fundo"></i><div class="fx-agir-texto"><strong${fxTip(a.titulo)}>${esc(a.titulo)}</strong><span${fxTip(a.detalhe)}>${esc(a.detalhe)}</span></div>${a.cartao||a.grupo?`<button type="button" class="fx-ver" ${a.cartao?`data-fx-cartao="${a.cartao}" data-fx-forcar`:`data-fx-ver-grupo="${a.grupo}"`}>Ver</button>`:''}</div>`).join(''):'<p class="fx-nada">nada pra agir agora</p>'}</div>`,'data-fx-onde-agir');
}
function fxContasHtml(){
 const c=fxCfg,prontas=fxContasProntas(),todas=fxContas().filter(x=>x.existe),age=fxPodeAgir();
 let local='';
 if(c){
  const f=fxLocalForm;
  const form=f?`<div class="fx-form" data-fx-local-form><label>Cidade de onde o motoboy sai<input data-fx-local-cidade data-fx-focus="local-cidade" list="fx-local-cidades" maxlength="100" value="${esc(f.cidade)}" ${f.salvando?'disabled':''}><datalist id="fx-local-cidades">${fxSugestoesCidades().map(x=>`<option value="${esc(x)}"></option>`).join('')}</datalist></label><label>Estoque (lote) de lá<select data-fx-local-lote ${f.salvando?'disabled':''}>${(c.lotes||[]).map(l=>`<option value="${esc(l)}" ${l===f.lote?'selected':''}>.${esc(l)}</option>`).join('')}</select></label><div class="fx-form-botoes"><button type="button" class="fx-botao is-primario" data-fx-local-salvar ${f.salvando?'disabled':''}>${f.salvando?'Salvando…':'Salvar'}</button><button type="button" class="fx-botao" data-fx-local-cancelar ${f.salvando?'disabled':''}>Cancelar</button></div><p class="fx-nota">A cidade é a que o Mercado Livre mostra na saída do Flex de cada conta. Ao salvar, o sistema conta as peças do estoque escolhido e só mexe nas contas cuja saída do Flex for nessa cidade. Vale na próxima conferência (até ${c.intervalo_min} min) ou ao clicar em Sincronizar Flex.</p></div>`:'';
  local=`<div class="fx-local" data-fx-local><span class="fx-cinza-texto">Saída do Flex:</span> <strong>${esc(fxLocal().cidade)}</strong> · estoque <strong>.${esc(fxLocal().lote)}</strong>${c.pode_alterar_local&&age&&!f?' <button type="button" class="lst-link" data-fx-local-alterar>alterar</button>':''}${c.local?.atualizado_por?`<span class="fx-nota">trocado por ${esc(c.local.atualizado_por)} ${esc(fxDesde(c.local.atualizado_em))}</span>`:''}${form}</div>`;
 }
 const grupos=fxGruposContas().map(g=>{
  const aberto=fxGruposAbertos.has(g.chave);
  return `<div class="fx-grupo${fxGrupoDestaque===g.chave?' is-destaque':''}" data-fx-grupo="${g.chave}"><button type="button" class="fx-grupo-topo" data-fx-grupo-abrir="${g.chave}" aria-expanded="${aberto}" ${g.contas.length?'':'disabled'}${fxTip(g.acao)}><i class="fx-ponto fx-${g.cor}-fundo"></i><span class="fx-grupo-nome">${esc(g.titulo)}</span><strong>${g.contas.length}</strong>${g.contas.length?`<span class="fx-seta${aberto?' is-aberta':''}">${catalogBarIcons.down}</span>`:''}</button>${aberto?`<div class="fx-grupo-corpo"><p class="fx-nota">${esc(g.acao)}</p>${g.contas.map(x=>`<div class="fx-grupo-conta"${fxTip(x.title)}><span>${esc(x.nome)}</span><span class="fx-cinza-texto">${esc(x.detalhe)}</span></div>`).join('')}</div>`:''}</div>`;
 }).join('');
 const nenhuma=c&&!c.contas.length?'<p class="fx-nota fx-pad">Nenhuma conta liberada — o sistema não mexe em nenhuma conta.</p>':'';
 return fxCaixa(`Contas — ${todas.filter(x=>prontas.has(x.id)).length} de ${todas.length} prontas`,local+nenhuma+(c?grupos:'<p class="fx-nota fx-pad">Carregando…</p>'),'data-fx-contas');
}
function fxDecideHtml(){
 const c=fxCfg;if(!c)return fxCaixa('Como o sistema decide','<p class="fx-nota fx-pad">Carregando…</p>','data-fx-regra');
 const cidade=fxCidade(),lote=fxLoteLocal(),f=fxAjusteForm,[modoTxt,modoCor]=FX_MODO[c.modo]||FX_MODO.desligado;
 const noFlex=fxContas().filter(x=>x.existe),ml=noFlex.filter(x=>x.plataforma==='ml').map(x=>(x.nome||'').trim()),shopee=noFlex.filter(x=>x.plataforma==='shopee').map(x=>(x.nome||'').trim());
 const linha=(rotulo,valor,title='',attr='')=>`<div class="fx-chave" ${attr}${fxTip(title)}><span class="fx-cinza-texto">${rotulo}</span> ${valor}</div>`,sn=v=>`<strong class="${v?'fx-verde-texto':''}">${fxSimNao(v)}</strong>`;
 let chaves;
 if(!f){
  chaves=linha('Modo:',fxChip(modoTxt,modoCor))+linha('DaVinci liga/desliga na Shopee:',sn(c.shopee_escrita))+linha(`Pedido Flex vai para o .${esc(lote)}:`,sn(c.pedido_no_sp))
   +linha('Kits entram:',sn(c.kits),`Kit (celular + fone, relógio…) entra no Flex pelo kit .${lote} do Bling — o estoque dele é o da peça mais escassa; sem o kit .${lote} cadastrado, não liga.`)
   +linha('Aprovar sozinho:',sn(c.aprovar_sozinho),`Com SIM, o sistema liga sozinho o Flex do anúncio que passou em tudo (conta pronta, anúncio ativo, ${c.n_liga}+ peças em ${cidade} conferidas no Bling). O que uma pessoa desligou espera aprovação.`,'data-fx-aprovar-sozinho')
   +linha('Contas no Flex:',`<strong>${ml.length}</strong> do ML${ml.length?` (${esc(ml.join(', '))})`:''} · <strong>${shopee.length}</strong> da Shopee`,[...ml.map(n=>`${n} (ML)`),...shopee.map(n=>`${n} (Shopee)`)].join('\n'),'data-fx-contas-no-flex')
   +`<p class="fx-nota">${c.ajustes?.atualizado_por?`trocado por ${esc(c.ajustes.atualizado_por)} ${esc(fxDesde(c.ajustes.atualizado_em))}`:'como está na configuração do servidor (ninguém trocou na tela ainda)'}</p>`;
 }else{
  const caixa=(campo,texto,attr='')=>`<label class="fx-linha-caixa" ${attr}><input type="checkbox" data-fx-ajuste="${campo}" ${f[campo]?'checked':''} ${f.salvando?'disabled':''}>${texto}</label>`;
  const grupos=[['ml','Mercado Livre'],['shopee','Shopee']].map(([p,t])=>[t,fxContasOpcoes().filter(o=>o.plataforma===p)]).filter(([,l])=>l.length);
  chaves=`<div class="fx-form" data-fx-ajustes-form><label>Modo<select data-fx-ajuste-modo ${f.salvando?'disabled':''}>${FX_MODOS_OPCOES.map(([v,t])=>`<option value="${v}" ${v===f.modo?'selected':''}>${esc(t)}</option>`).join('')}</select></label>`
   +caixa('shopee_escrita','DaVinci liga/desliga a Entrega Direta nos anúncios da Shopee')+caixa('pedido_no_sp',`Pedido Flex vai para o estoque .${esc(lote)} (${esc(cidade)})`)
   +caixa('kits',`Kits entram (só com tudo no .${esc(lote)}: vale o kit .${esc(lote)} do Bling)`)+caixa('aprovar_sozinho','Aprovar sozinho (liga o que passar em tudo; o desligado à mão espera aprovação)')
   +(grupos.length?`<div class="fx-contas-form" data-fx-ajustes-contas><strong>Contas em que o sistema mexe</strong>${grupos.map(([t,l])=>`<span class="fx-contas-grupo">${t}</span><div class="fx-contas-opcoes">${l.map(o=>`<label class="fx-linha-caixa"${fxTip(String(o.nome).trim())}><input type="checkbox" data-fx-ajuste-conta="${esc(o.id)}" ${f.contas.has(o.id)?'checked':''} ${f.salvando?'disabled':''}><span>${esc(String(o.nome).trim())}</span></label>`).join('')}</div>`).join('')}<p class="fx-nota">Desmarcar não desliga o Flex que já está ligado na conta — o sistema só para de mexer nela.</p></div>`:'')
   +`<div class="fx-form-botoes"><button type="button" class="fx-botao is-primario" data-fx-ajustes-salvar ${f.salvando?'disabled':''}>${f.salvando?'Salvando…':'Salvar'}</button><button type="button" class="fx-botao" data-fx-ajustes-cancelar ${f.salvando?'disabled':''}>Cancelar</button></div><p class="fx-nota">Pede confirmação antes. Vale na próxima conferência (até ${c.intervalo_min} min) ou ao clicar em Sincronizar Flex.</p></div>`;
 }
 const fantasmas=fxContas().filter(x=>!x.existe).length;
 const corpo=`<div class="fx-chaves" data-fx-ajustes><div class="fx-chaves-topo"><span class="fx-rotulo">Chaves do Flex</span>${c.pode_ajustar&&fxPodeAgir()&&!f?'<button type="button" class="lst-link" data-fx-ajustes-alterar>alterar</button>':''}</div>${chaves}</div>`
  +`<div class="fx-regras" data-fx-regras><span class="fx-rotulo">Regras</span><ol>${fxRegras().map(([a,b,r])=>`<li>${esc(a)}<strong>${esc(b)}</strong>${esc(r)}</li>`).join('')}</ol></div>`
  +`<p class="fx-nota">${c.ajustes?.contas_origem==='tela'?'A lista de contas é a escolhida nas Chaves do Flex.':'A lista de contas liberadas ainda é a da configuração do servidor (troque em Chaves do Flex › alterar).'}${fantasmas?` ${fantasmas} conta(s) da lista não existem mais no DaVinci.`:''}</p>`;
 return fxCaixa('Como o sistema decide',`<div class="fx-decide">${corpo}</div>`,'data-fx-regra');
}
function flexAnunciosPage(){
 fxAnunciosEnsure();
 const emergencia=fxEmergenciaAndando()?`<p class="fx-emergencia" role="status"><strong>Emergência em andamento.</strong> ${esc(fxAndamento(fxEmergencia))}</p>`:'';
 const erro=fxErro?`<p class="lst-erro" role="alert">${esc(fxErro)} <button type="button" class="lst-link" data-fx-atualizar>Tentar de novo</button></p>`:'';
 const titulo=`<p class="fx-subtitulo">Anúncios Flex — ${fxF.pecas==='com'?`só os que têm peça em ${esc(fxCidade())}`:fxF.pecas==='flex'?'com peça para ter Flex':'todos os anúncios'} <span>o que o sistema quer × o que está na plataforma</span></p>`;
 return `${fxBarra()}${emergencia}${fxCartoesHtml()}${erro}<div class="fx-split"><div class="fx-split-list">${titulo}${fxTabela()}${fxRodape()}</div><aside class="fx-lado" aria-label="Flex: onde agir, contas e regras">${fxAgirHtml()}${fxContasHtml()}${fxDecideHtml()}</aside></div>`;
}

// ─── A aba ───────────────────────────────────────────────────────────────────────────────────────
// A linha de vistas da aba Anúncios: a lista de sempre (listingsPage a põe no topo dela) e as duas do Flex
// (flexPage). Fica DENTRO da seção: o chrome.js sobe as seções com tabela depois de cada desenho. Sem acesso
// ao Flex ela não aparece e a aba Anúncios fica como era.
function flexSubTabs(){
 if(!flexAcesso.ok)return '';
 // Ao lado de "Anúncios Flex": quantos esperam aprovação (da lista dela, se já lida; senão do resumo que a
 // vista Pedidos Flex pediu).
 const esperando=fxLido?Number(fxResumo.aguardando)||0:typeof fpAguardando!=='undefined'&&fpAguardando?fpAguardando:0;
 const atual=productsView==='flex'?'anuncios':'todos';
 const botao=(id,label,title='')=>`<button type="button" role="tab" data-flex-sub="${id}" aria-selected="${atual===id}" class="${atual===id?'active':''}"${fxTip(title)}>${label}</button>`;
 return `<div class="reference-tabs fx-subtabs" role="tablist" aria-label="Vistas dos anúncios">${botao('todos','Todos os anúncios','A lista de anúncios das contas')}${botao('anuncios',`Anúncios Flex${esperando?` <span class="fx-subtab-n fx-subtab-espera">${qty(esperando)}</span>`:''}`,esperando?`${esperando} anúncio(s) esperando aprovação`:'Quais anúncios têm o Flex ligado e quais o sistema quer ligar ou desligar')}</div>`;
}
function flexPage(){
 if(!flexAcesso.ok)return '<section class="native-list flex-list"><p class="fx-nota fx-pad">Carregando…</p></section>';
 // A transportadora do Flex é lida com o Flex aberto, em qualquer das duas vistas (como na Logística).
 if(typeof fpTkEnsure==='function')fpTkEnsure();
 return `<section class="native-list flex-list" data-flex-sub-atual="anuncios">${flexSubTabs()}${flexAnunciosPage()}</section>`;
}
// Redesenha mantendo o foco (e o cursor) na busca e nos campos dos formulários, e a rolagem.
function fxRender(){
 if(!state)return;
 if(flexNoPainel()){pvPainelDesenhar();return;}
 const a=document.activeElement,key=a?.dataset?.fxFocus||'';let pos=null;
 if(key)try{pos=[a.selectionStart,a.selectionEnd];}catch(_){}
 const y=window.scrollY,frame=document.querySelector('[data-fx-frame],[data-fp-frame]'),left=frame?frame.scrollLeft:0;
 render();
 if(window.scrollY!==y)try{window.scrollTo(0,y);}catch(_){}
 const novo=document.querySelector('[data-fx-frame],[data-fp-frame]');if(novo&&left)novo.scrollLeft=left;
 if(!key)return;
 const el=document.querySelector(`[data-fx-focus="${key}"]`);
 if(el&&!el.disabled){el.focus();if(pos&&pos[0]!==null)try{el.setSelectionRange(pos[0],pos[1]);}catch(_){}}
}
function fxFecharMenu(){if(fxMenu){fxMenu='';return true;}return false;}

document.addEventListener('click',e=>{
 // A linha de vistas vale na aba Anúncios inteira: "Todos" volta à lista; "Anúncios Flex" abre o Flex.
 const sub=e.target.closest('[data-flex-sub]');
 if(sub&&page==='products'&&!editingProduct){
  const v=sub.dataset.flexSub;fxMenu='';if(typeof anuCloseAll==='function')anuCloseAll();
  if(v==='todos'){productsView='listings';render();return;}
  productsView='flex';fxRender();return;
 }
 if(!flexOnTab())return;
 if(flexSubDe()!=='anuncios')return;
 const menu=e.target.closest('[data-fx-menu]');
 if(menu){fxMenu=fxMenu===menu.dataset.fxMenu?'':menu.dataset.fxMenu;fxRender();return;}
 if(fxMenu&&!e.target.closest('[data-fx-menu-box]')){fxMenu='';fxRender();}
 if(e.target.closest('[data-fx-limpar]')){fxLimparFiltros();return;}
 if(e.target.closest('[data-fx-atualizar]')){fxCarregarTudo();return;}
 if(e.target.closest('[data-fx-sincronizar]')){fxSincronizar();return;}
 if(e.target.closest('[data-fx-ligar]')){fxLigarSelecionados();return;}
 if(e.target.closest('[data-fx-desligar]')){fxDesligarSelecionados();return;}
 if(e.target.closest('[data-fx-ver-todos]')){fxFiltrar({pecas:''});return;}
 const cartao=e.target.closest('[data-fx-cartao]');
 if(cartao){
  // O "Ver" de Onde agir hoje sempre LIGA o filtro (não desliga se já estava ligado).
  if(cartao.hasAttribute('data-fx-forcar')&&fxCartaoAtivo()===cartao.dataset.fxCartao)return;
  fxClicarCartao(cartao.dataset.fxCartao);return;
 }
 const verGrupo=e.target.closest('[data-fx-ver-grupo]');if(verGrupo){fxAbrirGrupo(verGrupo.dataset.fxVerGrupo);return;}
 const grupo=e.target.closest('[data-fx-grupo-abrir]');
 if(grupo){const k=grupo.dataset.fxGrupoAbrir;if(fxGruposAbertos.has(k))fxGruposAbertos.delete(k);else fxGruposAbertos.add(k);fxRender();return;}
 const aprovar=e.target.closest('[data-fx-aprovar]');if(aprovar){fxAprovar(aprovar.dataset.fxAprovar);return;}
 const pagina=e.target.closest('[data-fx-pagina]');
 if(pagina){if(pagina.disabled)return;fxPagina=Math.max(1,fxPagina+Number(pagina.dataset.fxPagina));fxCarregarAnuncios();return;}
 if(e.target.closest('[data-fx-local-alterar]')){fxGruposAbertos=new Set(fxGruposAbertos);fxLocalForm={...fxLocal(),salvando:false};fxRender();document.querySelector('[data-fx-local-cidade]')?.focus();return;}
 if(e.target.closest('[data-fx-local-cancelar]')){if(!fxLocalForm?.salvando){fxLocalForm=null;fxRender();}return;}
 if(e.target.closest('[data-fx-local-salvar]')){fxSalvarLocal();return;}
 if(e.target.closest('[data-fx-ajustes-alterar]')){fxAbrirAjustes();return;}
 if(e.target.closest('[data-fx-ajustes-cancelar]')){if(!fxAjusteForm?.salvando){fxAjusteForm=null;fxRender();}return;}
 if(e.target.closest('[data-fx-ajustes-salvar]')){fxSalvarAjustes();}
});
document.addEventListener('change',e=>{
 if(!flexOnTab()||flexSubDe()!=='anuncios')return;
 const t=e.target;
 if(t.matches?.('[data-fx-opcao]')){fxMenu='';fxFiltrar({[t.dataset.fxOpcao]:t.value});return;}
 if(t.matches?.('[data-fx-marcar]')){if(t.checked)fxMarcados.add(t.dataset.fxMarcar);else fxMarcados.delete(t.dataset.fxMarcar);fxRender();return;}
 if(t.matches?.('[data-fx-marcar-todos]')){fxMarcados=t.checked?new Set(fxMarcaveis().map(fxChave)):new Set();fxRender();return;}
 if(t.matches?.('[data-fx-local-lote]')&&fxLocalForm){fxLocalForm.lote=t.value;return;}
 if(t.matches?.('[data-fx-ajuste-modo]')&&fxAjusteForm){fxAjusteForm.modo=t.value;return;}
 if(t.matches?.('[data-fx-ajuste]')&&fxAjusteForm){fxAjusteForm[t.dataset.fxAjuste]=t.checked;return;}
 if(t.matches?.('[data-fx-ajuste-conta]')&&fxAjusteForm){if(t.checked)fxAjusteForm.contas.add(t.dataset.fxAjusteConta);else fxAjusteForm.contas.delete(t.dataset.fxAjusteConta);}
});
document.addEventListener('input',e=>{
 if(!flexOnTab()||flexSubDe()!=='anuncios')return;
 const t=e.target;
 if(t.matches?.('[data-fx-local-cidade]')&&fxLocalForm){fxLocalForm.cidade=t.value;return;}
 if(t.matches?.('[data-fx-busca]')){
  fxBusca=t.value;if(fxBuscaTimer)clearTimeout(fxBuscaTimer);
  // A busca espera a pessoa parar de digitar (350 ms).
  fxBuscaTimer=setTimeout(()=>{const v=fxBusca.trim();if(v!==fxF.busca&&flexOnTab())fxFiltrar({busca:v});},350);
 }
});
document.addEventListener('submit',e=>{if(e.target.matches?.('[data-fx-bar],[data-fp-bar]'))e.preventDefault();});
document.addEventListener('keydown',e=>{if(e.key==='Escape'&&flexOnTab()&&fxFecharMenu())fxRender();});
