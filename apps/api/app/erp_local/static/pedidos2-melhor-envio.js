'use strict';
// ─── Pedidos › subaba Envios Melhor Envio (13/12/2026) ───────────────────────────────────────────
// Pedido do dono em 13/12/2026 23h ("o sistema de melhor envio dentro do nosso sistema davinci, com a api dele, para
// ficar o mesmo jeito de dentro do bling ... uma sub aba de envios melhor envio, sempre em sedex correios, valor
// declarado de 1000, peso 0,500, 15 por 15 por 15 ... autorizada, depois leva para comprar etiqueta, e depois sai a
// etiqueta"): os pedidos de Envio próprio (o mesmo modo da coluna Envio) e, para cada um, o formulário do envio com as
// etapas Preenchido → Cotado → Autorizado → No carrinho → Comprado → Etiqueta gerada → Impressa → Rastreio. Tudo vem
// do DaVinci (routers/melhor_envio_envios.py, GET/PUT/POST /api/pedidos-venda/melhor-envio…), que fala com o Melhor
// Envio, confere a etapa, a permissão e a cerca. Aqui só a lista, o formulário e os botões que a resposta (`acoes` e
// `pode`) libera. O painel "Envio do pedido" (pedidos2-paineis.js) abre o formulário do pedido de envio próprio.
// Quem vê: o Pedidos inteiro, sempre; o de consulta, quem tem a linha "Pedidos — Envios Melhor Envio" dos grupos
// (nivel.js, erpPessoa.melhorEnvio). Comprar a etiqueta é a linha de baixo (melhor_envio_comprar); autorizar acima do
// frete projetado, só o administrador. Os atributos daqui são data-pme-*.
const PME_ROTA='/api/pedidos-venda/melhor-envio';
const PME_PAGE=50,PME_DIAS_LIDOS=90;
// Os campos do endereço, na ordem da tela (as chaves são as do Melhor Envio; services/melhor_envio_fluxo.limpar_endereco).
const PME_ENDERECO=[['name','Nome'],['document','CPF'],['company_document','CNPJ'],['state_register','Inscrição estadual'],['phone','Telefone'],['email','E-mail'],['postal_code','CEP'],['address','Endereço'],['number','Número'],['complement','Complemento'],['district','Bairro'],['city','Cidade'],['state_abbr','UF']];
const PME_CAIXA=[['altura','Altura (cm)'],['largura','Largura (cm)'],['comprimento','Comprimento (cm)'],['peso','Peso (kg)'],['valor_declarado','Valor declarado (R$)']];
// Na tela, os números como no Brasil (vírgula); no DaVinci, com ponto (pmeNumero).
const PME_PADRAO={servico_id:2,altura:'15',largura:'15',comprimento:'15',peso:'0,500',valor_declarado:'1000,00'};
const PME_SERVICOS=[[2,'SEDEX (Correios)'],[1,'PAC (Correios)']];
const pmeColunas=[['data','Data'],['plataforma','Plataforma'],['conta','Conta'],['cliente','Cliente'],['cidade','Cidade / UF'],['situacao','Situação'],['etapa','Etapa'],['frete','Frete (R$)'],['rastreio','Rastreio']].map(([key,label])=>({key,label}));
// A Etapa abre com as que ainda pedem etiqueta (o "A fazer" do DaVinci, routers/melhor_envio_envios._a_fazer).
const PME_ETAPAS_ABERTAS=['a_fazer','rascunho','cotado','autorizado','no_carrinho','comprado','etiqueta_gerada'];
const PME_ETAPAS_FABRICA=[['rascunho','Preenchido'],['cotado','Cotado'],['autorizado','Autorizado'],['no_carrinho','No carrinho'],['comprado','Comprado'],['etiqueta_gerada','Etiqueta gerada'],['impressa','Impressa'],['postado','Rastreio']];

// ─── Estado ──────────────────────────────────────────────────────────────────────────────────────
let pmeLista={estado:'',dados:null,erro:'',seq:0};
let pmeBusca='',pmeMenu='',pmeContaBusca='',pmeOffset=0,pmeFrameLeft=0,pmePicks=new Set(),pmeExcelOcupado=false;
let pmePlat=new Set(),pmeContas=new Set(),pmeEtapasOn=new Set(PME_ETAPAS_ABERTAS),pmeDataDe='',pmeDataAte='',pmeDataAtalho='';
// O pedido aberto no formulário (o número do Bling) e o que veio dele; `form` = o que está na tela (digitar não se
// perde num redesenho); `ocupado` = a ação em curso (os botões esperam).
let pmeAberto='';
let pmeFicha={estado:'',dados:null,erro:'',seq:0,form:null,ocupado:'',padrao:false,pdf:''};
const pmeNaTela=()=>typeof pvNaTela==='function'&&pvNaTela()&&pvSubaba==='melhorenvio';
const pmePode=()=>(pmeAberto?pmeFicha.dados?.pode:pmeLista.dados?.pode)||{};

// ─── Leitura e gravação ──────────────────────────────────────────────────────────────────────────
async function pmePedir(method,url,body){
 let r;
 try{r=await fetch(url,{method,credentials:'same-origin',headers:{Accept:'application/json',...(body?{'Content-Type':'application/json'}:{})},...(body?{body:JSON.stringify(body)}:{})});}
 catch(_){throw new Error('Sem resposta do DaVinci. Tente de novo.');}
 let d=null;try{d=await r.json();}catch(_){}
 if(r.ok)return d||{};
 const detalhe=d&&typeof d.detail==='object'&&d.detail?d.detail:null;
 const texto=r.status===401?'Sua sessão terminou. Entre de novo no DaVinci.':detalhe?.message||(r.status===403?'Sem a permissão Envios Melhor Envio no DaVinci.':r.status===404?'Pedido não encontrado.':davinciErrorText(d,r.status,false));
 throw Object.assign(new Error(texto),{detalhe,status:r.status,code:detalhe?.code||''});
}
function pmeEntrar(){pmeLista={...pmeLista,estado:''};if(!pmeVindoDoPainel)pmeAberto='';pmeVindoDoPainel=false;}
let pmeVindoDoPainel=false;
function pmeCarregar(forcar=false){
 if(!forcar&&pmeLista.estado)return;
 const seq=pmeLista.seq+1;pmeLista={...pmeLista,estado:'lendo',erro:'',seq};
 pmePedir('GET',`${PME_ROTA}?dias=${PME_DIAS_LIDOS}&filtro=todos`).then(d=>{
  if(seq!==pmeLista.seq)return;
  pmeLista={...pmeLista,estado:'ok',dados:d};
  const nums=new Set(pmeTodos().map(p=>p.numero));pmePicks=new Set([...pmePicks].filter(n=>nums.has(n)));
  if(pmeDataAtalho){const x=periodoDoAtalho(pmeDataAtalho);if(x){pmeDataDe=x.de;pmeDataAte=x.ate;}}
 }).catch(err=>{if(seq===pmeLista.seq)pmeLista={...pmeLista,estado:'erro',erro:err?.message||'Não foi possível ler os envios agora.'};})
 .finally(()=>{if(seq===pmeLista.seq&&pmeNaTela()&&!pmeAberto)pmeDesenhar();});
}
// O formulário a partir da resposta: o envio gravado ou, sem ele, a sugestão (o pedido, a NF e o remetente padrão).
function pmeFormDe(d){
 const e=d?.envio,s=d?.sugestao||{},b=e||s;
 const end=x=>Object.fromEntries(PME_ENDERECO.map(([k])=>[k,String(x?.[k]??'')]));
 return {servico_id:Number(b.servico_id)||PME_PADRAO.servico_id,altura:String(b.altura??PME_PADRAO.altura),largura:String(b.largura??PME_PADRAO.largura),
  comprimento:String(b.comprimento??PME_PADRAO.comprimento),peso:b.peso==null?PME_PADRAO.peso:pmeVirgula(b.peso),valor_declarado:b.valor_declarado==null?PME_PADRAO.valor_declarado:pmeVirgula(b.valor_declarado),
  destinatario:end(b.destinatario),remetente:end(b.remetente),nf_chave:String((e?e.nf_chave:s.nf_chave)||''),
  produtos:(Array.isArray(b.produtos)?b.produtos:[]).map(p=>({name:String(p?.name||''),quantity:Number(p?.quantity)||1,unitary_value:String(p?.unitary_value??'0')}))};
}
function pmeAbrir(numero){
 pmeAberto=String(numero);pmeFicha={estado:'',dados:null,erro:'',seq:pmeFicha.seq,form:null,ocupado:'',padrao:false,pdf:''};
 pmeLerFicha();
}
function pmeLerFicha(){
 const seq=pmeFicha.seq+1,numero=pmeAberto;pmeFicha={...pmeFicha,estado:'lendo',erro:'',seq};
 pmePedir('GET',`${PME_ROTA}/${encodeURIComponent(numero)}`).then(d=>{
  if(seq!==pmeFicha.seq||numero!==pmeAberto)return;
  pmeFicha={...pmeFicha,estado:'ok',dados:d,form:pmeFormDe(d)};
 }).catch(err=>{if(seq===pmeFicha.seq)pmeFicha={...pmeFicha,estado:'erro',erro:err?.message||'Não foi possível abrir o envio agora.'};})
 .finally(()=>{if(seq===pmeFicha.seq&&pmeNaTela()&&pmeAberto===numero)pmeDesenhar();});
}
// Os números como o DaVinci lê ("1.000,00" e "0,500" também valem).
// "1.000" no valor declarado é mil (o ponto de milhar); no peso, "0.500" é meio quilo.
const pmeNumero=(v,dinheiro=false)=>{const t=String(v??'').trim().replace(/\s|R\$/g,'');if(t.includes(','))return t.replace(/\./g,'').replace(',','.');return dinheiro&&/^\d{1,3}(\.\d{3})+$/.test(t)?t.replace(/\./g,''):t;};
const pmeVirgula=v=>String(v??'').replace('.',',');
// O que vai no PUT (o formulário na tela).
function pmeCorpo(f=pmeFicha.form){
 return {servico_id:Number(f.servico_id),altura:Number(pmeNumero(f.altura)),largura:Number(pmeNumero(f.largura)),comprimento:Number(pmeNumero(f.comprimento)),
  peso:pmeNumero(f.peso),valor_declarado:pmeNumero(f.valor_declarado,true),
  destinatario:f.destinatario,remetente:f.remetente,produtos:f.produtos,nf_chave:f.nf_chave,remetente_padrao:pmeFicha.padrao===true};
}
const pmeAcoes=()=>Array.isArray(pmeFicha.dados?.acoes)?pmeFicha.dados.acoes:[];
// O que está na tela é diferente do que o DaVinci tem gravado?
const pmeMexido=()=>!!pmeFicha.form&&(pmeFicha.padrao===true||JSON.stringify(pmeCorpo())!==JSON.stringify(pmeCorpo(pmeFormDe(pmeFicha.dados))));
const pmeEdita=()=>pmeAcoes().includes('salvar')&&pmePode().editar===true;
// Uma ação do envio: o POST (antes, quando o formulário pode mudar, grava o que está na tela). A resposta é o
// formulário inteiro de novo; o erro aparece em vermelho e fica gravado no envio (o DaVinci guarda). Devolve o erro
// (ou null), já com a ação terminada: quem encadeia outra ação (Autorizar → carrinho) faz depois.
// salvar:true grava sempre; 'mexido', só quando a pessoa mudou algo depois de gravar (antes do Autorizar e do carrinho:
// sem isso o envio iria com o endereço de antes e o campo voltaria sozinho ao que era). Se o que mudou pede outra
// cotação, o DaVinci volta o envio para antes do frete: a ação não segue, e a frase diz o que fazer.
async function pmeFazer(acao,corpo,{salvar=false}={}){
 if(pmeFicha.ocupado)return Object.assign(new Error('Aguarde a ação em curso.'),{code:'ocupado'});
 const numero=pmeAberto,url=`${PME_ROTA}/${encodeURIComponent(numero)}`;
 pmeFicha={...pmeFicha,ocupado:acao,erro:''};pmeDesenhar();
 let falha=null;
 try{
  let d=null;
  if((salvar===true||(salvar==='mexido'&&pmeMexido()))&&pmeEdita()){
   d=await pmePedir('PUT',url,pmeCorpo());pmeLista={...pmeLista,estado:''};
   if(numero===pmeAberto)pmeFicha={...pmeFicha,dados:d,form:pmeFormDe(d),padrao:false};
   if(salvar==='mexido'&&!(d.acoes||[]).includes(acao))throw new Error('O que você mudou foi gravado, mas muda o frete: cote de novo antes de autorizar.');
  }
  if(acao!=='salvar')d=await pmePedir('POST',`${url}/${acao}`,corpo||{});
  pmeLista={...pmeLista,estado:''};
  if(numero===pmeAberto)pmeFicha={...pmeFicha,dados:d,form:pmeFormDe(d)};
 }catch(err){
  falha=err||new Error('Não foi possível agora.');
  if(numero===pmeAberto){
   pmeFicha={...pmeFicha,erro:falha.message||'Não foi possível agora.'};
   // A falha também fica no envio: a releitura traz o erro gravado e a etapa em que parou.
   if(falha.status&&falha.status!==422&&falha.status!==403)pmePedir('GET',url).then(d=>{if(numero===pmeAberto&&!pmeFicha.ocupado){pmeFicha={...pmeFicha,dados:d,form:pmeFicha.form||pmeFormDe(d)};pmeDesenhar();}}).catch(()=>{});
  }
 }finally{
  if(numero===pmeAberto){pmeFicha={...pmeFicha,ocupado:''};if(pmeNaTela())pmeDesenhar();}
 }
 return falha;
}

// ─── Textos ──────────────────────────────────────────────────────────────────────────────────────
const pmeReais=v=>v===null||v===undefined||v===''?pvDash:brl(v);
function pmeData(v,hora=false){
 const s=String(v||'');if(!s)return pvDash;
 const d=new Date(s);if(Number.isNaN(d.getTime()))return s;
 const o={timeZone:'America/Sao_Paulo',day:'2-digit',month:'2-digit',year:'numeric',...(hora?{hour:'2-digit',minute:'2-digit'}:{})};
 return d.toLocaleString('pt-BR',o).replace(',','');
}
const pmeAmbiente=a=>a==='sandbox'?'<span class="pme-ambiente is-sandbox" title="Ambiente de teste do Melhor Envio: nada é cobrado de verdade">Sandbox (teste)</span>':'<span class="pme-ambiente is-producao" title="Melhor Envio de verdade: comprar gasta o saldo">Produção</span>';
function pmeSemToken(d){
 if(!d||d.token!==false)return '';
 return '<p class="pme-aviso is-erro" role="alert">Falta o token do Melhor Envio no DaVinci. Sem ele nada é cotado nem comprado (o administrador cola o token em Conciliação › Amazon › Melhor Envio).</p>';
}
const pmeEtapaNome=e=>e?.status_nome||'';

// ─── A lista ─────────────────────────────────────────────────────────────────────────────────────
// 13/12/2026 (dono: "tem que ter o mesmo padrão de linhas organizacional do nosso sistema já hoje"): o molde das
// outras listas da tela Pedidos (a Manutenção, pedidos2-manutencao.js, e a própria Pedidos). A barra: a busca,
// Plataforma, Contas e Etapa (nada marcado = todas; "(N)" = quantas marcadas), Data (o dia da venda), Layout (as
// colunas e a ordem delas, guardadas no navegador), Excel, Remetente padrão e Atualizar; no fim, o ambiente e a
// contagem. A tabela: a caixinha, o Pedido marketplace com o copiar (o número do sistema na dica) e as colunas do
// Layout; 50 por página, Anterior | Próxima. A lista é lida uma vez (os últimos 90 dias, todas as etapas) e filtrada
// aqui; a Etapa já abre com as que ainda pedem etiqueta (o "A fazer" do DaVinci). Clicar na linha abre o envio.
// O envio cancelado não vale mais: o pedido que segue valendo e sem rastreio volta para "A fazer" (senão sumiria da
// lista, com a caixa por mandar); "Envio cancelado" é o que não pede mais nada.
const pmeVivo=p=>p.envio&&p.envio.status!=='cancelado'?p.envio:null;
const pmeEtapaDe=p=>{const v=pmeVivo(p);if(v?.status)return v.status;const fim=p.rastreio_logistica?'logistica':/^cancel/i.test(String(p.situacao||'').trim())?'pedido_cancelado':'';return fim?(p.envio?'cancelado':fim):'a_fazer';};
function pmeEtapaOpcoes(){
 const lista=Array.isArray(pmeLista.dados?.etapas)&&pmeLista.dados.etapas.length?pmeLista.dados.etapas.map(x=>[x.chave,x.nome]):PME_ETAPAS_FABRICA;
 return [['a_fazer','A fazer'],...lista.filter(([k])=>k!=='cancelado'),['cancelado','Envio cancelado'],['logistica','Rastreio já na Logística'],['pedido_cancelado','Pedido cancelado']];
}
const pmeTodos=()=>Array.isArray(pmeLista.dados?.pedidos)?pmeLista.dados.pedidos:[];
const pmeMarca=()=>!pvConsulta();
// O dia da venda no horário de Brasília (AAAA-MM-DD), o que o filtro Data compara.
const pmeDia=v=>{const m=/^(\d{2})\/(\d{2})\/(\d{4})/.exec(pmeData(v));return m?`${m[3]}-${m[2]}-${m[1]}`:'';};
const pmeCidade=p=>[p.cidade,String(p.uf||'').toUpperCase()].filter(Boolean).join(' / ');
const pmeFreteDe=p=>{const e=pmeVivo(p);const v=e?.valor_a_pagar??e?.frete_cotado;return v===null||v===undefined||v===''?null:v;};
const pmeRastreio=p=>pmeVivo(p)?.rastreio||p.rastreio_logistica||'';
const pmeTexto=p=>pvNorm([p.numero,p.pedido_marketplace,p.cliente,p.conta,p.cidade,p.uf,p.situacao,pmeRastreio(p),pmeEtapaNome(p.envio)].filter(Boolean).join(' '));

// Layout: as colunas à vista e a ordem (chaves próprias, não as da subaba Pedidos).
const PME_COLUNAS_KEY='erp.pedidos2.melhorenvio.colunas';
const PME_ORDEM={attr:'data-pme-ordem',colunas:['erp.pedidos2.melhorenvio.colunas_ordem',()=>pmeColunas],desenhar:foco=>pmeDesenhar(foco)};
let pmeEscolha=null;
function pmeEscolhida(key){
 if(!pmeEscolha){pmeEscolha={};try{const s=JSON.parse(localStorage.getItem(PME_COLUNAS_KEY)||'{}');if(s&&typeof s==='object')for(const c of pmeColunas)if(typeof s[c.key]==='boolean')pmeEscolha[c.key]=s[c.key];}catch(_){}}
 return pmeEscolha[key]??true;
}
function pmeColunaMarca(keys,on){
 pmeEscolhida('');for(const k of keys)pmeEscolha[k]=on;
 try{localStorage.setItem(PME_COLUNAS_KEY,JSON.stringify(Object.fromEntries(pmeColunas.map(c=>[c.key,pmeEscolhida(c.key)]))));}catch(_){}
}
const pmeVisiveis=()=>ordemLista(PME_ORDEM).filter(c=>pmeEscolhida(c.key));

// Filtros.
function pmePassa(p,fora=''){
 if(fora!=='plataforma'&&pmePlat.size&&!pmePlat.has(p.plataforma||''))return false;
 if(fora!=='conta'&&pmeContas.size&&!pmeContas.has(p.conta||''))return false;
 if(fora!=='etapa'&&pmeEtapasOn.size&&!pmeEtapasOn.has(pmeEtapaDe(p)))return false;
 if(fora!=='data'&&(pmeDataDe||pmeDataAte)){const d=pmeDia(p.data);if(!d||(pmeDataDe&&d<pmeDataDe)||(pmeDataAte&&d>pmeDataAte))return false;}
 const q=pvNorm(pmeBusca.trim());
 if(q){const t=pmeTexto(p);if(!q.split(/\s+/).every(x=>t.includes(x)))return false;}
 return true;
}
const pmeFiltrados=()=>pmeTodos().filter(p=>pmePassa(p));
const pmeMarcadas=key=>key==='plataforma'?pmePlat:key==='conta'?pmeContas:pmeEtapasOn;
function pmeOpcoesBarra(key){
 if(key==='etapa')return pmeEtapaOpcoes();
 const vals=new Set(pmeTodos().map(p=>(key==='plataforma'?p.plataforma:p.conta)||''));
 const texto=v=>v?(key==='plataforma'?nomePlataforma(v):v):pvDash;
 return [...vals].map(v=>[v,texto(v)]).sort((a,b)=>(a[0]?1:0)-(b[0]?1:0)||pvAZ(a[1],b[1]));
}

// A barra.
const PME_BARRA_NOMES={plataforma:'Plataforma',conta:'Contas',etapa:'Etapa'};
function pmeFiltroBarra(key){
 const aberto=pmeMenu===key,marcadas=pmeMarcadas(key),nome=PME_BARRA_NOMES[key],on=marcadas.size>0;
 let menu='';
 if(aberto){
  let opcoes=pmeOpcoesBarra(key),busca='';
  if(key==='conta'){
   busca=`<label class="lst-menu-search">${catalogBarIcons.search}<input data-pme-contas-q data-pme-focus="contas-q" value="${esc(pmeContaBusca)}" placeholder="Buscar conta..." aria-label="Buscar conta" autocomplete="off"></label>`;
   const q=pvNorm(pmeContaBusca.trim());if(q)opcoes=opcoes.filter(([,t])=>pvNorm(t).includes(q));
  }
  const corpo=opcoes.map(([v,t])=>`<label><input type="checkbox" data-pme-opcao="${key}" value="${esc(v)}" ${marcadas.has(v)?'checked':''}>${esc(t)}</label>`).join('')||`<p class="catalog-bar-note">${key==='conta'&&pmeContaBusca.trim()?'Nenhuma conta encontrada.':'Nada para filtrar ainda.'}</p>`;
  menu=`<div class="catalog-bar-menu lst-menu pv-menu" data-pme-menu-box="${key}" role="group" aria-label="${nome}">${busca}<div class="catalog-bar-menu-head"><button type="button" data-pme-todas="${key}">Marcar todas</button><span aria-hidden="true">·</span><button type="button" data-pme-nenhuma="${key}">Limpar</button></div><div class="catalog-bar-options">${corpo}</div></div>`;
 }
 const dica=key==='etapa'?' title="Em que passo está o envio no Melhor Envio"':'';
 return `<div class="catalog-bar-filter" data-pme-menu-wrap><button type="button" class="catalog-bar-button${on?' is-filtered':''}" data-pme-menu="${key}" aria-haspopup="true" aria-expanded="${aberto}"${dica}>${esc(on?`${nome} (${marcadas.size})`:nome)}${catalogBarIcons.down}</button>${menu}</div>`;
}
// Data: Limpar, os atalhos (periodoCaixinhas, do app.js), De e Até; como a da Pedidos e a da Manutenção.
function pmeDataMenu(){
 const aberto=pmeMenu==='data',on=!!(pmeDataDe||pmeDataAte);
 const linha=(k,label,valor)=>`<label class="pv-data-linha"><span>${label}</span><input type="date" data-pme-data="${k}" data-pme-focus="data-${k}" value="${esc(valor)}" aria-label="Data ${label==='De'?'de':'até'}"></label>`;
 const menu=aberto?`<div class="catalog-bar-menu lst-menu pv-menu pv-menu-data" data-pme-menu-box="data" role="group" aria-label="Data"><div class="catalog-bar-menu-head"><button type="button" data-pme-data-limpar>Limpar</button></div><div class="catalog-bar-options pv-data-atalhos">${periodoCaixinhas('data-pme-data-atalho',pmeDataAtalho)}</div><div class="pv-data">${linha('de','De',pmeDataDe)}${linha('ate','Até',pmeDataAte)}</div></div>`:'';
 return `<div class="catalog-bar-filter" data-pme-menu-wrap><button type="button" class="catalog-bar-button${on?' is-filtered':''}" data-pme-menu="data" aria-haspopup="true" aria-expanded="${aberto}" title="Dia da venda">Data${catalogBarIcons.down}</button>${menu}</div>`;
}
function pmeLayoutMenu(){
 const aberto=pmeMenu==='layout',cheio=pmeColunas.some(c=>!pmeEscolhida(c.key));
 const linha=c=>`<div class="p2-layout-row" data-pme-layout-linha="${c.key}">${ordemAlca(PME_ORDEM,c.key)}<label><input type="checkbox" data-pme-coluna="${c.key}" ${pmeEscolhida(c.key)?'checked':''}>${esc(c.label)}</label></div>`;
 const menu=aberto?`<div class="catalog-bar-menu p2-layout-menu lst-menu pv-menu" data-pme-menu-box="layout" role="group" aria-label="Layout"><div class="catalog-bar-menu-head"><button type="button" data-pme-layout-todas>Marcar todas</button><span aria-hidden="true">·</span><button type="button" data-pme-layout-nenhuma>Limpar</button>${ordemOriginal(PME_ORDEM)}</div><div class="p2-layout-options">${ordemLista(PME_ORDEM).map(linha).join('')}</div></div>`:'';
 return `<div class="catalog-bar-filter" data-pme-menu-wrap><button type="button" class="catalog-bar-button${cheio?' is-filtered':''}" data-pme-menu="layout" aria-haspopup="true" aria-expanded="${aberto}" title="Escolher as colunas que a lista mostra">Layout${catalogBarIcons.down}</button>${menu}</div>`;
}
function pmeContagem(){
 if(pmeLista.estado!=='ok'&&!pmeLista.dados)return pmeLista.estado==='erro'?plural(0,'pedido','pedidos'):'Carregando…';
 const total=plural(pmeFiltrados().length,'pedido','pedidos');
 if(!pmeMarca())return total;
 const n=pmePicks.size;
 return `${total} · ${plural(n,'selecionado','selecionados')}${n?'<button type="button" data-pme-picks-limpar aria-label="Limpar seleção" title="Limpar seleção">×</button>':''}`;
}
function pmeBarra(){
 const d=pmeLista.dados;
 const excel=pmeMarca()?`<button type="button" class="catalog-bar-button" data-pme-excel ${pmeExcelOcupado?'disabled':''} title="Baixar os marcados ou, sem marcados, a lista filtrada, nas colunas do Layout">${catalogBarIcons.download}Excel</button>`:'';
 const remetente=pmePode().ver?'<button type="button" class="catalog-bar-button" data-pme-remetente title="O remetente que entra nos envios novos">Remetente padrão</button>':'';
 return `<form id="pme-bar" class="catalog-bar pv-bar pme-bar" role="search" data-pme-bar><label class="catalog-bar-search">${catalogBarIcons.search}<input data-pme-busca data-pme-focus="q" value="${esc(pmeBusca)}" maxlength="120" placeholder="Buscar por número ou nome..." aria-label="Buscar por número ou nome" title="Número do pedido no sistema ou no marketplace, cliente, conta, cidade ou rastreio" autocomplete="off"></label>${pmeFiltroBarra('plataforma')}${pmeFiltroBarra('conta')}${pmeFiltroBarra('etapa')}${pmeDataMenu()}${pmeLayoutMenu()}${excel}${remetente}<button type="button" class="catalog-bar-button catalog-bar-primary" data-pme-reler title="Ler de novo os envios">${catalogBarIcons.refresh}Atualizar</button><div class="catalog-bar-end">${d?pmeAmbiente(d.ambiente):''}<span class="catalog-bar-count" data-pme-contagem>${pmeContagem()}</span></div></form>`;
}

// A tabela.
function pmeEtapaSelo(p){
 const e=pmeVivo(p),k=pmeEtapaDe(p);
 if(!e&&p.envio)return k==='cancelado'?'<span class="pme-selo is-cancelado">Envio cancelado</span>':`<span class="pme-selo is-novo"${pvTip('O envio de antes foi cancelado')}>A fazer</span>`;
 if(!e)return k==='logistica'?'<span class="pme-selo is-fora">Rastreio já na Logística</span>':k==='pedido_cancelado'?'<span class="pme-selo is-cancelado">Pedido cancelado</span>':'<span class="pme-selo is-novo">A fazer</span>';
 const classe=e.erro?'is-erro':e.status==='postado'||e.status==='impressa'?'is-pronto':'is-andando';
 return `<span class="pme-selo ${classe}"${pvTip(e.erro||'')}>${esc(e.status_nome)}${e.erro?' · com erro':''}</span>`;
}
function pmeCelula(k,p){
 if(k==='data')return `<td>${esc(pmeData(p.data))}</td>`;
 if(k==='plataforma'){const nome=nomePlataforma(p.plataforma||'');return nome?`<td class="pv-plataforma" title="${esc(nome)}">${pvPlataformaMarca({plataforma:nome,channel:p.plataforma})}</td>`:`<td class="pv-plataforma">${pvDash}</td>`;}
 if(k==='conta')return `<td><span class="pv-linha"${pvTip(p.conta)}>${esc(p.conta||pvDash)}</span></td>`;
 if(k==='cliente')return `<td><span class="pv-linha"${pvTip(p.cliente)}>${esc(p.cliente||pvDash)}</span></td>`;
 if(k==='cidade')return `<td><span class="pv-linha"${pvTip(pmeCidade(p))}>${esc(pmeCidade(p)||pvDash)}</span></td>`;
 if(k==='situacao')return `<td><span class="pv-linha">${esc(p.situacao||pvDash)}</span></td>`;
 if(k==='etapa')return `<td class="pme-etapa-celula">${pmeEtapaSelo(p)}</td>`;
 if(k==='frete'){const v=pmeFreteDe(p);return `<td class="pv-right pme-num">${v===null?pvDash:pvMoney(v)}</td>`;}
 return `<td><span class="pv-linha pv-mono">${esc(pmeRastreio(p)||pvDash)}</span></td>`;
}
function pmeLinha(p){
 const numero=p.pedido_marketplace||'';
 const pick=pmeMarca()?`<td class="pv-pick"><input type="checkbox" data-pme-pick="${esc(p.numero)}" ${pmePicks.has(p.numero)?'checked':''} aria-label="Marcar o pedido ${esc(numero||p.numero)}"></td>`:'';
 const copia=numero?`<button type="button" class="pv-copiar" data-copy="${esc(numero)}" title="Copiar o número do pedido" aria-label="Copiar o número do pedido ${esc(numero)}">${icon('copy')}</button>`:'';
 const pedido=`<td class="pv-numero"><span class="pv-pedido"><span class="pv-num pv-mono" data-pme-abrir="${esc(p.numero)}" title="No sistema: ${esc(p.numero)}">${esc(numero||p.numero)}</span>${copia}</span></td>`;
 return `<tr data-pme-linha="${esc(p.numero)}" tabindex="0" aria-label="Abrir o envio do pedido ${esc(p.numero)}">${pick}${pedido}${pmeVisiveis().map(c=>pmeCelula(c.key,p)).join('')}<td class="pv-resto" aria-hidden="true"></td></tr>`;
}
// As larguras (as mesmas da lista Pedidos onde a coluna é a mesma): somadas, o mínimo da tabela; abaixo dele a
// moldura rola para o lado, sem espremer.
const PME_COL={data:'pv-col-data',plataforma:'pv-col-plataforma',conta:'pv-col-conta',cliente:'pv-col-cliente',cidade:'pme-col-cidade',situacao:'pme-col-situacao',etapa:'pme-col-etapa',frete:'pv-col-total',rastreio:'pme-col-rastreio'};
const PME_PX={pick:34,pedido:214,data:88,plataforma:84,conta:170,cliente:210,cidade:180,situacao:130,etapa:170,frete:96,rastreio:150};
function pmeTabela(){
 const cols=pmeVisiveis(),marca=pmeMarca(),lista=pmeFiltrados();
 if(pmeOffset>=lista.length)pmeOffset=Math.max(0,Math.floor((lista.length-1)/PME_PAGE)*PME_PAGE);
 const pagina=lista.slice(pmeOffset,pmeOffset+PME_PAGE),todos=pagina.length>0&&pagina.every(p=>pmePicks.has(p.numero));
 const head=`${marca?`<th class="pv-pick"><input type="checkbox" data-pme-pick-todos ${todos?'checked':''} aria-label="Marcar os pedidos desta página"></th>`:''}<th class="pv-numero">Pedido marketplace</th>${cols.map(c=>`<th data-column="${c.key}"${ordemTh(PME_ORDEM,c.key)}${c.key==='frete'?' class="pv-right"':''}>${esc(c.label)}</th>`).join('')}<th class="pv-resto" aria-hidden="true"></th>`;
 const vazio=pmeLista.estado==='ok'||pmeLista.dados?'Nenhum pedido de envio próprio com estes filtros.':pmeLista.estado==='erro'?'':'Carregando os pedidos de envio próprio…';
 const corpo=pagina.length?pagina.map(pmeLinha).join(''):`<tr class="pv-vazio"><td colspan="${cols.length+(marca?3:2)}">${esc(vazio)}</td></tr>`;
 const minimo=(marca?PME_PX.pick:0)+PME_PX.pedido+cols.reduce((n,c)=>n+(PME_PX[c.key]||0),0);
 return `<div class="p2-frame p2-list-frame pv-frame pme-frame" data-pme-frame><table class="p2-grid pv-grid pme-grid" data-pme-grid style="min-width:${minimo}px;width:100%"><colgroup>${marca?'<col class="pv-col-pick">':''}<col class="pv-col-pedido_marketplace">${cols.map(c=>`<col class="${PME_COL[c.key]}">`).join('')}<col class="pv-col-resto"></colgroup><thead><tr>${head}</tr></thead><tbody>${corpo}</tbody></table></div>`;
}
function pmePaginador(){
 const total=pmeFiltrados().length,de=total?pmeOffset+1:0,ate=Math.min(pmeOffset+PME_PAGE,total);
 return `<div class="lst-pager pv-pager"><span>${qty(de)}–${qty(ate)} de ${qty(total)}</span><div><button type="button" class="lst-page" data-pme-pagina="-1" ${pmeOffset<=0?'disabled':''}>Anterior</button><button type="button" class="lst-page" data-pme-pagina="1" ${pmeOffset+PME_PAGE>=total?'disabled':''}>Próxima</button></div></div>`;
}
function pmeListaPagina(){
 pmeCarregar();
 const erro=pmeLista.estado==='erro'?`<p class="lst-erro" role="alert">${esc(pmeLista.erro)} <button type="button" class="lst-link" data-pme-reler>Tentar de novo</button></p>`:'';
 const total=pmeLista.dados?.total,mais=total>pmeTodos().length?`<p class="pme-nota">Mostrando os ${qty(pmeTodos().length)} mais novos de ${qty(total)}.</p>`:'';
 return `${pmeBarra()}${pmeSemToken(pmeLista.dados)}${erro}<div class="pv-split"><div class="pv-split-list">${pmeTabela()}${pmePaginador()}${mais}</div></div>`;
}

// O Excel: os marcados ou, sem marcados, a lista filtrada (todas as páginas); Pedido marketplace, o número do
// sistema e as colunas do Layout, na ordem da tela. Vazio é célula vazia; o Frete é número.
const PME_XLS={data:12,plataforma:14,conta:22,cliente:30,cidade:24,situacao:16,etapa:20,frete:12,rastreio:18};
function pmeExcel(){
 if(!pmeMarca()||pmeExcelOcupado)return;
 const linhas=pmePicks.size?pmeTodos().filter(p=>pmePicks.has(p.numero)):pmeFiltrados();
 if(!linhas.length){message('Nada para baixar: nenhum pedido com estes filtros.',true);return;}
 const cols=pmeVisiveis(),nomeEtapa=new Map(pmeEtapaOpcoes());
 const valor=(k,p)=>{
  if(k==='data'){const d=pmeData(p.data);return d===pvDash?null:d;}
  if(k==='plataforma')return nomePlataforma(p.plataforma||'')||null;
  if(k==='cidade')return pmeCidade(p)||null;
  if(k==='etapa')return pmeVivo(p)?.status_nome||nomeEtapa.get(pmeEtapaDe(p))||null;
  if(k==='frete'){const v=pmeFreteDe(p);return v===null||!Number.isFinite(Number(v))?null:Number(v);}
  if(k==='rastreio')return pmeRastreio(p)||null;
  return p[k]||null;
 };
 const cabeca=['Pedido marketplace','Pedido no sistema',...cols.map(c=>c.label)];
 const corpo=linhas.map(p=>[p.pedido_marketplace||null,p.numero||null,...cols.map(c=>valor(c.key,p))]);
 pmeExcelOcupado=true;
 try{xlsxDownload(`envios-melhor-envio-${localDay()}.xlsx`,xlsxWorkbook('Envios Melhor Envio',cabeca,corpo,{widths:[22,14,...cols.map(c=>PME_XLS[c.key])],money:cols.flatMap((c,n)=>c.key==='frete'?[n+2]:[])}));}
 finally{pmeExcelOcupado=false;}
}

// ─── O formulário ────────────────────────────────────────────────────────────────────────────────
function pmeEtapas(e,etapas){
 const lista=Array.isArray(etapas)&&etapas.length?etapas.map(x=>[x.chave,x.nome]):PME_ETAPAS_FABRICA;
 const cancelado=e?.status==='cancelado',atual=e?lista.findIndex(([k])=>k===e.status):-1;
 return `<ol class="pme-etapas${cancelado?' is-cancelado':''}" aria-label="Etapas do envio">${lista.map(([k,nome],i)=>{
  const feito=!cancelado&&atual>=0&&i<=atual,agora=!cancelado&&i===atual;
  const erro=!cancelado&&e?.erro&&i===atual+1;
  return `<li class="pme-etapa${feito?' is-feita':''}${agora?' is-atual':''}${erro?' is-erro':''}" data-pme-etapa="${k}"${agora?' aria-current="step"':''}><span class="pme-etapa-bola">${feito?'✓':i+1}</span><span class="pme-etapa-nome">${esc(nome)}</span></li>`;
 }).join('')}</ol>${cancelado?`<p class="pme-aviso is-erro">Envio cancelado${e.cancelado_por?` por ${esc(e.cancelado_por)}`:''} em ${esc(pmeData(e.cancelado_em,true))}. Salve o formulário para começar outro.</p>`:''}`;
}
function pmeCampo(rotulo,chave,valor,{decimal=false,dica='',max=150,largura='',lista=null,trava=false}={}){
 const off=trava||!pmeEdita()?' disabled':'';
 const campo=lista?`<select data-pme-campo="${chave}"${off}>${lista.map(([v,t])=>`<option value="${esc(v)}" ${String(v)===String(valor)?'selected':''}>${esc(t)}</option>`).join('')}</select>`
  :`<input data-pme-campo="${chave}" data-pme-focus="${chave}" type="text" value="${esc(valor)}" maxlength="${max}" autocomplete="off"${decimal?' inputmode="decimal"':''}${off}>`;
 return `<label class="pme-campo${largura?` is-${largura}`:''}"><span>${esc(rotulo)}</span>${campo}${dica?`<small>${esc(dica)}</small>`:''}</label>`;
}
function pmeEndereco(qual,titulo,extra=''){
 const f=pmeFicha.form[qual];
 const largura={name:'larga',address:'larga',email:'media',complement:'media',city:'media',state_abbr:'curta',number:'curta',postal_code:'curta'};
 const pular=qual==='destinatario'?['state_register']:[];
 return `<section class="pme-cartao" data-pme-cartao="${qual}"><h3>${esc(titulo)}</h3><div class="pme-campos">${PME_ENDERECO.filter(([k])=>!pular.includes(k)).map(([k,r])=>pmeCampo(r,`${qual}.${k}`,f[k],{largura:largura[k]||'',max:k==='state_abbr'?2:150})).join('')}</div>${extra}</section>`;
}
function pmePacote(){
 const f=pmeFicha.form,mexido=['servico_id','altura','largura','comprimento','peso','valor_declarado'].some(k=>Number(pmeNumero(f[k],k==='valor_declarado'))!==Number(pmeNumero(PME_PADRAO[k],k==='valor_declarado')));
 const volta=mexido&&pmeEdita()?'<button type="button" class="lst-link" data-pme-padrao>Voltar ao padrão (SEDEX, 15×15×15, 0,500 kg, R$ 1.000)</button>':'';
 return `<section class="pme-cartao" data-pme-cartao="pacote"><h3>Pacote</h3><div class="pme-campos">${pmeCampo('Serviço','servico_id',f.servico_id,{lista:PME_SERVICOS,largura:'media'})}${PME_CAIXA.map(([k,r])=>pmeCampo(r,k,f[k],{decimal:true,largura:'curta',max:12})).join('')}</div>${volta}</section>`;
}
function pmeNota(){
 const s=pmeFicha.dados?.sugestao||{},f=pmeFicha.form;
 const info=s.nf_numero||s.nf_emitente?`<p class="pme-nota">NF ${esc(s.nf_numero||'')}${s.nf_emitente?` · ${esc(s.nf_emitente)}`:''}</p>`:'';
 return `<section class="pme-cartao" data-pme-cartao="nota"><h3>Nota fiscal</h3><div class="pme-campos">${pmeCampo('Chave da NF (44 números)','nf_chave',f.nf_chave,{max:60,largura:'larga',dica:'Os Correios pedem a nota no envio com CNPJ.'})}</div>${info}</section>`;
}
function pmeProdutos(){
 const lista=pmeFicha.form.produtos;
 const linhas=lista.length?lista.map(p=>`<tr><td>${esc(p.name)}</td><td class="pme-num">${qty(p.quantity)}</td><td class="pme-num">${esc(pmeReais(p.unitary_value))}</td></tr>`).join(''):'<tr><td colspan="3">Sem produtos no pedido.</td></tr>';
 return `<section class="pme-cartao" data-pme-cartao="produtos"><h3>Produtos</h3><table class="pme-mini"><thead><tr><th>Produto</th><th>Qtd.</th><th>Valor</th></tr></thead><tbody>${linhas}</tbody></table></section>`;
}
function pmeFrete(){
 const e=pmeFicha.dados?.envio,s=pmeFicha.dados?.sugestao||{};
 const projetado=e?.frete_projetado??s.frete_projetado;
 const linha=(r,v)=>`<div class="pme-linha"><span>${esc(r)}</span><strong>${v}</strong></div>`;
 const acima=e?.frete_cotado&&projetado&&Number(e.frete_cotado)>Number(projetado);
 const partes=[
  linha('Frete cotado',e?.frete_cotado?`${esc(pmeReais(e.frete_cotado))}${e.prazo_dias?` · ${qty(e.prazo_dias)} ${e.prazo_dias===1?'dia':'dias'}`:''}`:'ainda não cotado'),
  linha('Frete projetado (Tabela de Preços)',projetado?esc(pmeReais(projetado)):'sem frete projetado na conta'),
  acima?`<p class="pme-aviso">O frete passou do projetado em ${esc(pmeReais(Number(e.frete_cotado)-Number(projetado)))}.</p>`:'',
  e?.autorizado_em?linha('Autorizado',`${esc(pmeData(e.autorizado_em,true))}${e.autorizado_por?` · ${esc(e.autorizado_por)}`:''}`)+(e.autorizacao_texto?`<p class="pme-nota">${esc(e.autorizacao_texto)}</p>`:''):'',
  e?.me_protocolo?linha('Pedido no Melhor Envio',esc(e.me_protocolo)):'',
  e?.me_preco?linha('Valor da etiqueta',esc(pmeReais(e.me_preco))):'',
  e?.comprado_em?linha('Comprada',`${esc(pmeData(e.comprado_em,true))}${e.comprado_por?` · ${esc(e.comprado_por)}`:''}`):'',
  pmeEtiquetaLinhas(e,linha),
  e?.rastreio?linha('Rastreio',`${esc(e.rastreio)}<button type="button" class="pv-copiar" data-copy="${esc(e.rastreio)}" title="Copiar o rastreio" aria-label="Copiar o rastreio">${icon('copy')}</button>`):'',
  pmeAmazonLinhas(linha)
 ];
 return `<section class="pme-cartao" data-pme-cartao="frete"><h3>Frete e etiqueta</h3>${partes.join('')}</section>`;
}
// 14/12/2026: a etiqueta guardada no DaVinci sai junto com a DANFE simplificada do Bling 104 (a mesma junção do
// Controle de Estoque); sem ela guardada, o link do Melhor Envio.
function pmeEtiquetaDaVinci(){
 const g=pmeFicha.dados?.etiqueta_davinci;
 return g?.guardada?`${PME_ROTA}/${encodeURIComponent(pmeAberto)}/etiqueta`:'';
}
function pmeEtiquetaLinhas(e,linha){
 // Pedido Cancelado ou em Aguardando cancelamento: nem o link do DaVinci, nem o do Melhor Envio (o aviso do alto diz).
 if(pmeFicha.dados?.pedido?.preso)return e?.impresso_em||e?.gerado_em?linha('Etiqueta','não pode ser impressa'):'';
 const g=pmeFicha.dados?.etiqueta_davinci||{},nossa=pmeEtiquetaDaVinci();
 if(nossa){
  const texto=g.danfe?'Abrir etiqueta + DANFE':'Abrir etiqueta';
  const nota=g.danfe?'<p class="pme-nota">Sai junto com a DANFE simplificada do Bling 104.</p>':'<p class="pme-aviso">A DANFE simplificada ainda não chegou ao DaVinci: por enquanto sai só a etiqueta.</p>';
  return linha('Etiqueta',`<a href="${esc(nossa)}" target="_blank" rel="noopener" data-pme-pdf>${texto}</a>`)+nota;
 }
 const url=pmeFicha.pdf||e?.etiqueta_url;
 if(!url)return '';
 const nota=e?.impresso_em?'<p class="pme-aviso">A etiqueta não ficou guardada no DaVinci: abra pelo Melhor Envio e imprima a DANFE simplificada à parte.</p>':'';
 return linha('Etiqueta',`<a href="${esc(url)}" target="_blank" rel="noopener" data-pme-pdf>Abrir o PDF</a>`)+nota;
}
// O aviso à Amazon de que o pedido saiu (Correios, SEDEX e o rastreio): o DaVinci faz sozinho quando o rastreio chega.
function pmeAmazonLinhas(linha){
 const a=pmeFicha.dados?.amazon;
 if(!a)return '';
 if(a.avisado_em)return linha('Amazon',`avisada em ${esc(pmeData(a.avisado_em,true))}`)+(a.aviso?`<p class="pme-nota">${esc(a.aviso)}</p>`:'');
 if(a.aviso)return `<p class="pme-aviso" data-pme-amazon>Amazon não avisada: ${esc(a.aviso)}</p>`;
 return '';
}
function pmeHistorico(){
 const h=(pmeFicha.dados?.envio?.historico||[]).slice().reverse();
 if(!h.length)return '';
 return `<section class="pme-cartao is-inteiro" data-pme-cartao="historico"><h3>Histórico</h3><ul class="pme-historico">${h.map(x=>`<li><span>${esc(pmeData(x.quando,true))}</span><strong>${esc(x.etapa)}</strong><span>${esc(x.quem||'')}</span>${x.detalhe?`<small>${esc(x.detalhe)}</small>`:''}</li>`).join('')}</ul></section>`;
}
// Os botões: só os da etapa (`acoes` da resposta) que a pessoa pode (`pode`).
function pmeBotoes(){
 const a=new Set(pmeAcoes()),p=pmePode(),e=pmeFicha.dados?.envio,oc=pmeFicha.ocupado,off=oc?' disabled':'';
 const b=(acao,texto,classe='',dica='')=>`<button type="button" class="${classe}" data-pme-acao="${acao}"${dica?` title="${esc(dica)}"`:''}${off}>${oc===acao?'Aguarde…':esc(texto)}</button>`;
 const lista=[];
 if(p.editar){
  if(a.has('salvar'))lista.push(b('salvar','Salvar','secondary'));
  if(a.has('cotar'))lista.push(b('cotar',e?.frete_cotado?'Cotar de novo':'Cotar frete',a.has('autorizar')?'secondary':'','Grava o formulário e pergunta o frete ao Melhor Envio'));
  if(a.has('autorizar'))lista.push(b('autorizar','Autorizar','','Confere o frete com o projetado e põe o envio no carrinho do Melhor Envio (ainda não gasta)'));
  if(a.has('carrinho'))lista.push(b('carrinho','Pôr no carrinho','','Leva o envio ao carrinho do Melhor Envio (ainda não gasta)'));
 }
 if(a.has('comprar'))lista.push(p.comprar?b('comprar',`Comprar etiqueta${e?.valor_a_pagar?` (${pmeReais(e.valor_a_pagar)})`:''}`,'pme-comprar','Compra a etiqueta: gasta o saldo do Melhor Envio'):'<span class="pme-nota">Comprar a etiqueta é de quem tem a permissão "comprar" (Cadastros › Usuários grupos).</span>');
 if(p.editar){
  if(a.has('gerar'))lista.push(b('gerar','Gerar etiqueta'));
  if(a.has('imprimir'))lista.push(b('imprimir',e?.impresso_em?'Imprimir de novo':'Imprimir etiqueta'));
  if(a.has('rastreio')&&!e?.rastreio)lista.push(b('rastreio','Buscar rastreio','secondary'));
  if(pmeFicha.dados?.amazon?.pode_avisar)lista.push(b('avisar-amazon','Avisar a Amazon','secondary','Confirma na Amazon que o pedido saiu: Correios, SEDEX e o rastreio'));
 }
 if(p.excluir&&a.has('cancelar'))lista.push(b('cancelar','Cancelar envio','danger'));
 if(!p.editar&&!lista.length)lista.push('<span class="pme-nota">Só consulta: sem a permissão Editar de Envios Melhor Envio.</span>');
 return `<div class="pme-botoes" data-pme-botoes>${lista.join('')}</div>`;
}
function pmeFichaPagina(){
 const d=pmeFicha.dados,voltar='<button type="button" class="pv-botao pme-voltar" data-pme-voltar>← Envios</button>';
 if(pmeFicha.estado==='erro'&&!d)return `<div class="pme-topo">${voltar}</div><p class="lst-erro" role="alert">${esc(pmeFicha.erro)} <button type="button" class="lst-link" data-pme-ficha-reler>Tentar de novo</button></p>`;
 if(!d||!pmeFicha.form)return `<div class="pme-topo">${voltar}</div><p class="pme-nota">Abrindo o envio do pedido ${esc(pmeAberto)}…</p>`;
 const p=d.pedido||{},e=d.envio;
 const sub=[p.pedido_marketplace,p.conta,p.plataforma,p.situacao].filter(Boolean).map(esc).join(' · ');
 const modo=p.envio_modo&&p.envio_modo!=='proprio'?`<p class="pme-aviso">Este pedido não é de envio próprio (${esc(p.envio_nome||p.envio_modo)}): confira antes de comprar a etiqueta.</p>`:'';
 const rastreioLog=p.rastreio_logistica&&!e?.rastreio?`<p class="pme-aviso">A Logística já tem um rastreio deste pedido (${esc(p.rastreio_logistica)}).</p>`:'';
 const falha=pmeFicha.erro||e?.erro||'';
 // O aviso que repete a falha de cima sai uma vez só.
 const avisos=(d.sugestao?.avisos||[]).filter(t=>t&&t!==falha).map(t=>`<p class="pme-aviso">${esc(t)}</p>`).join('');
 const erro=falha?`<p class="pme-aviso is-erro" role="alert" data-pme-erro>${esc(falha)}</p>`:'';
 const padrao=pmeEdita()?`<label class="pme-marca"><input type="checkbox" data-pme-guardar ${pmeFicha.padrao?'checked':''}>Guardar como remetente padrão</label>`:'';
 return `<div class="pme-topo">${voltar}<div class="pme-titulos"><h2>Envio do pedido ${esc(p.numero||pmeAberto)}</h2><p>${sub}</p></div>${pmeAmbiente(e?.ambiente||d.ambiente)}</div>${pmeSemToken(d)}${pmeEtapas(e,d.etapas)}${erro}${modo}${rastreioLog}${avisos}${pmeBotoes()}<div class="pme-grade">${pmePacote()}${pmeFrete()}${pmeEndereco('destinatario','Destinatário')}${pmeEndereco('remetente','Remetente',padrao)}${pmeNota()}${pmeProdutos()}${pmeHistorico()}</div>`;
}
function pmePagina(){
 const consulta=pvConsulta();
 return `<section class="native-list pv-list pv-melhor-envio${consulta?' pv-consulta':''}${!pmeAberto&&!pmeMarca()?' pv-sem-pick':''}${!pmeAberto&&pmeLista.estado==='lendo'&&pmeLista.dados?' is-loading':''}" data-pv-melhor-envio>${!consulta&&pvOwnTab()?salesTabs():''}${pvSubabas()}${pmeAberto?pmeFichaPagina():pmeListaPagina()}</section>`;
}

// ─── Desenho ─────────────────────────────────────────────────────────────────────────────────────
// Redesenha pela tela de sempre (pvRender), devolvendo o foco (o campo ou a caixinha em que a pessoa estava), o
// cursor e a rolagem da página e a da moldura.
const PME_FOCO_ATTRS=['data-pme-focus','data-pme-opcao','data-pme-coluna','data-pme-todas','data-pme-nenhuma','data-pme-menu','data-pme-pagina','data-pme-pick','data-pme-pick-todos','data-pme-layout-todas','data-pme-layout-nenhuma','data-pme-ordem-original','data-pme-data-limpar','data-pme-data-atalho','data-pme-excel','data-pme-reler'];
function pmeFocoDe(el){
 if(!el||el===document.body||!el.getAttribute||!el.closest?.('#content'))return '';
 const attr=PME_FOCO_ATTRS.find(a=>el.hasAttribute(a));if(!attr)return '';
 const valor=attr==='data-pme-opcao'?`[value="${pvSel(el.value)}"]`:'';
 return `[${attr}="${pvSel(el.getAttribute(attr))}"]${valor}`;
}
function pmeDesenhar(foco){
 if(!pmeNaTela())return;
 const a=document.activeElement,seletor=foco||pmeFocoDe(a);let pos=null;
 if(!foco&&a?.dataset?.pmeFocus)try{pos=[a.selectionStart,a.selectionEnd];}catch(_){}
 const y=window.scrollY,layout=document.querySelector('[data-pme-menu-box="layout"]')?.scrollTop;
 pvRender();
 const caixa=document.querySelector('[data-pme-menu-box="layout"]');if(caixa&&layout)caixa.scrollTop=layout;
 if(window.scrollY!==y)try{window.scrollTo(0,y);}catch(_){}
 if(!seletor)return;
 const el=document.querySelector(seletor);if(!el||el.disabled)return;
 el.focus();if(pos&&pos[0]!==null&&pos[0]!==undefined)try{el.setSelectionRange(pos[0],pos[1]);}catch(_){}
}
function pmeMudouFiltro(){pmeOffset=0;pmeDesenhar();}
// Depois de cada desenho da lista (pvAfterRender chama com a subaba aberta): o copiar encostado no número, a
// rolagem da moldura de antes e o menu aberto dentro da janela.
function pmeDepois(){
 if(pmeAberto)return;
 const table=document.querySelector('table[data-pme-grid]');if(table)pvAlinharCopiar(table);
 const frame=document.querySelector('[data-pme-frame]');if(frame&&pmeFrameLeft)frame.scrollLeft=pmeFrameLeft;
 const box=document.querySelector('[data-pme-menu-box]');
 if(box){box.style.transform='';const r=box.getBoundingClientRect(),w=document.documentElement.clientWidth;if(r.width&&w){let dx=0;if(r.right>w-8)dx=w-8-r.right;if(r.left+dx<8)dx=8-r.left;if(dx)box.style.transform=`translateX(${Math.round(dx)}px)`;}}
}
document.addEventListener('scroll',e=>{const t=e.target;if(t&&t.nodeType===1&&t.matches('[data-pme-frame]'))pmeFrameLeft=t.scrollLeft;},true);

// ─── Janelas (Comprar, Autorizar acima, Cancelar, Remetente padrão) ──────────────────────────────
function pmeJanela(id,titulo,corpo,botao,classe,ir){
 const d=openProductDialog(id,titulo,`<button type="button" class="pm-fin-x" data-pme-fechar aria-label="Fechar" title="Fechar">×</button><div class="pr-corpo pme-corpo">${corpo}</div><p class="p2-dialog-error" role="alert" hidden></p><div class="form-footer"><button type="button" class="secondary" data-pme-fechar>Voltar</button><button type="button" class="${classe}" data-pme-ir>${esc(botao)}</button></div>`);
 d.classList.add('pm-fin-dialog','pr-dialog','pme-dialog');
 const fechar=()=>{if(d.dataset.busy==='1')return;if(d.isConnected){actionKeysDrop(d.dataset.idemScope);d.remove();}};
 d.addEventListener('click',async e=>{
  if(e.target.closest('[data-pme-fechar]')){fechar();return;}
  if(!e.target.closest('[data-pme-ir]')||d.dataset.busy==='1')return;
  const erro=d.querySelector('.p2-dialog-error');erro.hidden=true;
  d.dataset.busy='1';d.querySelectorAll('button').forEach(x=>{x.disabled=true;});
  try{await ir(d);d.dataset.busy='';fechar();}
  catch(err){d.dataset.busy='';d.querySelectorAll('button').forEach(x=>{x.disabled=false;});erro.textContent=err?.message||'Não foi possível agora.';erro.hidden=false;}
 });
 d.addEventListener('keydown',e=>{if(e.key==='Escape'){e.preventDefault();e.stopPropagation();fechar();}});
 return d;
}
// Comprar: a janela diz o valor e que gasta o saldo; o valor vai junto (o DaVinci recusa se o preço mudou).
function pmeComprarAbrir(){
 const e=pmeFicha.dados?.envio,valor=e?.valor_a_pagar;if(!e||!valor)return;
 const teste=e.ambiente==='sandbox';
 // Já tem rastreio na Logística ou uma etiqueta guardada que não é deste envio: comprar seria pagar a segunda.
 const p=pmeFicha.dados?.pedido||{},outra=p.rastreio_logistica?`a Logística já tem o rastreio ${p.rastreio_logistica}`:pmeFicha.dados?.etiqueta_davinci?.guardada&&!e.etiqueta_guardada_em?'já existe uma etiqueta guardada no DaVinci':'';
 const fora=p.envio_modo&&p.envio_modo!=='proprio'?p.envio_nome||p.envio_modo:'';
 const dobro=outra?`<p class="pme-aviso is-erro" role="alert" data-pme-dobro>Atenção: ${esc(outra)} para este pedido. Comprar agora paga uma SEGUNDA etiqueta.</p>`:fora?`<p class="pme-aviso is-erro" role="alert" data-pme-dobro>Atenção: este pedido não é de envio próprio (${esc(fora)}).</p>`:'';
 // O DaVinci confere de novo na hora de pagar: sem o aviso acima, ele recusa e diz o porquê; o clique seguinte é de quem leu.
 let avisado=!!dobro;
 const corpo=`<p class="pr-pergunta">Comprar a etiqueta ${esc(e.servico_nome||'SEDEX')} do pedido ${esc(pmeAberto)} por <strong>${esc(pmeReais(valor))}</strong>?</p>${dobro}<p class="pme-nota">${teste?'Ambiente de TESTE (sandbox): o saldo é de mentira, nada é cobrado.':'Isto GASTA o saldo do Melhor Envio. Cancelar depois só devolve o dinheiro se for feito em até 12 horas e antes da postagem.'}</p><p class="pme-nota">Para: ${esc(e.destinatario?.name||'')} · ${esc([e.destinatario?.city,e.destinatario?.state_abbr].filter(Boolean).join(' / '))}</p>`;
 pmeJanela('pme-comprar','Comprar etiqueta',corpo,`Comprar por ${pmeReais(valor)}`,'',async()=>{
  try{await pmeFazerJanela('comprar',avisado?{valor,mesmo_assim:true}:{valor});}
  catch(err){if(err?.code==='ja_tem_etiqueta')avisado=true;throw err;}
 });
}
// A ação feita de dentro da janela: o erro volta para a janela (ela fica aberta).
async function pmeFazerJanela(acao,corpo){
 const numero=pmeAberto,url=`${PME_ROTA}/${encodeURIComponent(numero)}/${acao}`;
 pmeFicha={...pmeFicha,ocupado:acao};pmeDesenhar();
 try{
  const d=await pmePedir('POST',url,corpo);
  // Cancelado: o link do PDF era da etiqueta que não vale mais.
  if(numero===pmeAberto)pmeFicha={...pmeFicha,dados:d,form:pmeFormDe(d),erro:'',...(acao==='cancelar'?{pdf:''}:{})};
  pmeLista={...pmeLista,estado:''};
  return d;
 }catch(err){
  pmePedir('GET',`${PME_ROTA}/${encodeURIComponent(numero)}`).then(d=>{if(numero===pmeAberto){pmeFicha={...pmeFicha,dados:d};pmeDesenhar();}}).catch(()=>{});
  throw err;
 }finally{if(numero===pmeAberto){pmeFicha={...pmeFicha,ocupado:''};pmeDesenhar();}}
}
function pmeAcimaAbrir(texto){
 const e=pmeFicha.dados?.envio;
 const corpo=`<p class="pr-pergunta">${esc(texto)}</p><p class="pme-nota">Frete cotado ${esc(pmeReais(e?.frete_cotado))} · projetado ${esc(pmeReais(e?.frete_projetado))}. Autorizar mesmo assim (fica gravado que foi você)?</p>`;
 pmeJanela('pme-acima','Autorizar acima do projetado',corpo,'Autorizar mesmo assim','',async()=>{
  await pmeFazerJanela('autorizar',{forcar:true});
  pmeCarrinhoDepois();
 });
}
// Autorizado: o envio vai direto ao carrinho do Melhor Envio (não gasta nada; traz o preço final da etiqueta).
function pmeCarrinhoDepois(){if(pmeAcoes().includes('carrinho'))pmeFazer('carrinho');}
function pmeCancelarAbrir(){
 const e=pmeFicha.dados?.envio;if(!e)return;
 const pago=['comprado','etiqueta_gerada','impressa','postado'].includes(e.status);
 // A Amazon já soube deste rastreio: a etiqueta nova não troca sozinha o que ela mostra ao cliente.
 const amazon=pmeFicha.dados?.amazon?.avisado_em?'<p class="pme-aviso">A Amazon já foi avisada com este rastreio: se fizer outra etiqueta, troque o rastreio na Seller Central.</p>':'';
 const corpo=`<p class="pr-pergunta">Cancelar o envio do pedido ${esc(pmeAberto)}?</p><p class="pme-nota">${pago?'A etiqueta já foi comprada: o Melhor Envio só devolve o valor se o cancelamento for em até 12 horas e antes da postagem.':e.status==='no_carrinho'?(e.erro_etapa==='comprar'?'A última tentativa de comprar deu erro: o DaVinci pergunta antes ao Melhor Envio se ela foi paga e só cancela se não foi.':'O envio sai do carrinho do Melhor Envio (nada foi pago).'):'Nada foi enviado ao Melhor Envio ainda.'}</p>${amazon}<label class="pr-campo"><span>Motivo</span><input data-pme-motivo maxlength="200" autocomplete="off" placeholder="ex.: cliente cancelou"></label>`;
 pmeJanela('pme-cancelar','Cancelar envio',corpo,'Cancelar o envio','danger',async d=>{
  await pmeFazerJanela('cancelar',{motivo:String(d.querySelector('[data-pme-motivo]')?.value||'').trim()});
 });
}
// O remetente padrão (o que entra nos envios novos de todas as contas).
async function pmeRemetenteAbrir(){
 let atual;
 try{atual=await pmePedir('GET',`${PME_ROTA}/remetente`);}catch(err){message(err?.message||'Não foi possível ler o remetente.',true);return;}
 const dados=atual?.dados||{},edita=pmePode().editar===true;
 const campos=PME_ENDERECO.map(([k,r])=>`<label class="pr-campo"><span>${esc(r)}</span><input data-pme-rem="${k}" value="${esc(dados[k]||'')}" maxlength="${k==='state_abbr'?2:150}" autocomplete="off"${edita?'':' disabled'}></label>`).join('');
 const faltas=(atual?.faltas||[]).length?`<p class="pme-aviso">Falta: ${esc(atual.faltas.join(', '))}</p>`:'';
 const quem=atual?.atualizado_por?`<p class="pme-nota">Gravado por ${esc(atual.atualizado_por)} em ${esc(pmeData(atual.atualizado_em,true))}.</p>`:'';
 const d=pmeJanela('pme-remetente','Remetente padrão',`${faltas}<div class="pme-rem-campos">${campos}</div>${quem}`,'Gravar','',async d2=>{
  const novo=Object.fromEntries(PME_ENDERECO.map(([k])=>[k,String(d2.querySelector(`[data-pme-rem="${k}"]`)?.value||'').trim()]));
  await pmePedir('PUT',`${PME_ROTA}/remetente`,{dados:novo});
  message('Remetente padrão gravado.');
 });
 if(!edita)d.querySelector('[data-pme-ir]')?.remove();
}

// ─── Cliques e campos ────────────────────────────────────────────────────────────────────────────
async function pmeAcao(acao){
 if(acao==='salvar'){if(!await pmeFazer('salvar',null,{salvar:true}))message('Envio salvo.');return;}
 if(acao==='cotar'){await pmeFazer('cotar',{},{salvar:true});return;}
 if(acao==='autorizar'){
  const err=await pmeFazer('autorizar',{forcar:false},{salvar:'mexido'});
  if(!err){pmeCarrinhoDepois();return;}
  // Acima do projetado (ou sem ele): o administrador autoriza na janela; os outros ficam com o aviso.
  if((err.code==='acima_do_projetado'||err.code==='sem_projetado')&&pmePode().autorizar_acima)pmeAcimaAbrir(err.message);
  return;
 }
 if(acao==='comprar'){pmeComprarAbrir();return;}
 if(acao==='cancelar'){pmeCancelarAbrir();return;}
 if(acao==='imprimir'){
  if(await pmeFazer('imprimir',{}))return;
  const url=pmeEtiquetaDaVinci()||pmeFicha.dados?.envio?.etiqueta_url;
  if(url&&(/^https:\/\//.test(url)||url.startsWith(PME_ROTA))){pmeFicha={...pmeFicha,pdf:url};pmeDesenhar();try{window.open(url,'_blank','noopener');}catch(_){}}
  return;
 }
 await pmeFazer(acao,{},{salvar:'mexido'});
}
document.addEventListener('submit',e=>{if(e.target?.matches?.('[data-pme-bar]'))e.preventDefault();});
document.addEventListener('click',e=>{
 const t=e.target;
 // O botão do painel "Envio do pedido" (pedidos2-paineis.js) abre o formulário do pedido aqui.
 const doPainel=t.closest?.('[data-pme-painel]');
 if(doPainel){pmeIrDoPainel(doPainel.dataset.pmePainel);return;}
 if(!pmeNaTela()||t.closest('dialog'))return;
 // Clique fora fecha o menu aberto da barra: o clique segue para onde foi e, se não fizer mais nada, a tela é
 // desenhada sem o menu no fim (como na Manutenção).
 const fechou=!!pmeMenu&&!t.closest('[data-pme-menu-wrap]');
 if(fechou)pmeMenu='';
 const menu=t.closest('[data-pme-menu]');
 if(menu){const k=menu.dataset.pmeMenu;if(pmeMenu===k)pmeMenu='';else{pmeMenu=k;if(k==='conta')pmeContaBusca='';}pmeDesenhar();return;}
 const todas=t.closest('[data-pme-todas]'),nenhuma=t.closest('[data-pme-nenhuma]');
 if(todas||nenhuma){const k=(todas||nenhuma).dataset[todas?'pmeTodas':'pmeNenhuma'],alvo=pmeMarcadas(k);alvo.clear();if(todas)pmeOpcoesBarra(k).forEach(([v])=>alvo.add(v));pmeMudouFiltro();return;}
 if(t.closest('[data-pme-data-limpar]')){pmeDataDe='';pmeDataAte='';pmeDataAtalho='';pmeMudouFiltro();return;}
 if(t.closest('[data-pme-layout-todas]')){pmeColunaMarca(pmeColunas.map(c=>c.key),true);pmeDesenhar('[data-pme-layout-todas]');return;}
 if(t.closest('[data-pme-layout-nenhuma]')){pmeColunaMarca(pmeColunas.map(c=>c.key),false);pmeDesenhar('[data-pme-layout-nenhuma]');return;}
 const pagina=t.closest('[data-pme-pagina]');
 if(pagina&&!pagina.disabled){pmeOffset=Math.max(0,pmeOffset+Number(pagina.dataset.pmePagina)*PME_PAGE);pmeDesenhar();return;}
 if(t.closest('[data-pme-picks-limpar]')){pmePicks.clear();pmeDesenhar();return;}
 if(t.closest('[data-pme-excel]')){pmeExcel();return;}
 // A linha abre o envio (a caixinha e o copiar, não).
 const abrir=t.closest('[data-pme-abrir],[data-pme-linha]');
 if(abrir&&!t.closest('a,.pv-pick,[data-copy]')){pmeAbrir(abrir.dataset.pmeAbrir||abrir.dataset.pmeLinha);pmeDesenhar();return;}
 if(t.closest('[data-pme-voltar]')){pmeAberto='';pmeLista={...pmeLista,estado:pmeLista.estado==='ok'?'':pmeLista.estado};pmeDesenhar();return;}
 if(t.closest('[data-pme-reler]')){pmeMenu='';pmeCarregar(true);pmeDesenhar();return;}
 if(t.closest('[data-pme-ficha-reler]')){pmeLerFicha();pmeDesenhar();return;}
 if(t.closest('[data-pme-remetente]')){pmeRemetenteAbrir();return;}
 if(t.closest('[data-pme-padrao]')&&pmeFicha.form){Object.assign(pmeFicha.form,PME_PADRAO);pmeDesenhar();return;}
 const acao=t.closest('[data-pme-acao]');
 if(acao&&!acao.disabled){pmeAcao(acao.dataset.pmeAcao);return;}
 if(fechou)pmeDesenhar();
});
document.addEventListener('keydown',e=>{
 if(!pmeNaTela())return;
 if(e.key==='Escape'&&pmeMenu&&!e.target?.closest?.('dialog')){const era=pmeMenu;pmeMenu='';pmeDesenhar(`[data-pme-menu="${era}"]`);return;}
 if(e.key!=='Enter')return;
 if(e.target?.matches?.('[data-pme-menu-box] input')){e.preventDefault();return;}
 const linha=e.target?.matches?.('[data-pme-linha]')?e.target:null;
 if(linha){e.preventDefault();pmeAbrir(linha.dataset.pmeLinha);pmeDesenhar();}
});
document.addEventListener('input',e=>{
 if(!pmeNaTela())return;
 const t=e.target;
 if(t.matches?.('[data-pme-busca]')){pmeBusca=t.value;pmeMudouFiltro();return;}
 if(t.matches?.('[data-pme-contas-q]')){pmeContaBusca=t.value;pmeDesenhar();return;}
 if(t.matches?.('input[data-pme-campo]')&&pmeFicha.form){
  const [a,b]=t.dataset.pmeCampo.split('.');
  if(b)pmeFicha.form[a][b]=t.value;else pmeFicha.form[a]=t.value;
 }
});
document.addEventListener('change',e=>{
 if(!pmeNaTela())return;
 const t=e.target;if(t.closest?.('dialog'))return;
 if(t.matches?.('[data-pme-opcao]')){const alvo=pmeMarcadas(t.dataset.pmeOpcao);if(t.checked)alvo.add(t.value);else alvo.delete(t.value);pmeMudouFiltro();return;}
 if(t.matches?.('[data-pme-coluna]')){pmeColunaMarca([t.dataset.pmeColuna],t.checked);pmeDesenhar();return;}
 if(t.matches?.('[data-pme-data-atalho]')){pmeDataAtalho=t.checked?t.dataset.pmeDataAtalho:'';const x=pmeDataAtalho?periodoDoAtalho(pmeDataAtalho):null;pmeDataDe=x?x.de:'';pmeDataAte=x?x.ate:'';pmeMudouFiltro();return;}
 if(t.matches?.('[data-pme-data]')){if(t.dataset.pmeData==='de')pmeDataDe=t.value;else pmeDataAte=t.value;pmeDataAtalho='';pmeMudouFiltro();return;}
 if(t.matches?.('[data-pme-pick]')){if(t.checked)pmePicks.add(t.dataset.pmePick);else pmePicks.delete(t.dataset.pmePick);pmeDesenhar();return;}
 if(t.matches?.('[data-pme-pick-todos]')){const pagina=pmeFiltrados().slice(pmeOffset,pmeOffset+PME_PAGE);for(const p of pagina){if(t.checked)pmePicks.add(p.numero);else pmePicks.delete(p.numero);}pmeDesenhar();return;}
 if(t.matches?.('select[data-pme-campo]')&&pmeFicha.form){pmeFicha.form[t.dataset.pmeCampo]=Number(t.value);pmeDesenhar();return;}
 if(t.matches?.('[data-pme-guardar]')){pmeFicha={...pmeFicha,padrao:t.checked};return;}
 // Os números do pacote: o desenho mostra o "Voltar ao padrão" quando mudam.
 if(t.matches?.('input[data-pme-campo]')&&PME_CAIXA.some(([k])=>k===t.dataset.pmeCampo))pmeDesenhar();
});
// Do painel "Envio do pedido": a subaba abre direto no formulário do pedido.
function pmeIrDoPainel(numero){
 if(!/^\d{1,20}$/.test(String(numero||''))||typeof pvTemSubaba!=='function'||!pvTemSubaba('melhorenvio'))return;
 pmeVindoDoPainel=true;
 if(typeof pvIrParaSubaba==='function')pvIrParaSubaba('melhorenvio');
 pmeVindoDoPainel=false;
 pmeAbrir(numero);
 if(typeof pvRender==='function')pvRender();
}
