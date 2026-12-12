'use strict';
// M-176 (29/11/2026): storeSituation é o filtro Situação da barra do Pedidos 2 (pedidos2.js): null =
// sem filtro; senão a lista dos ids marcados (e "sem"). Abre só em Em aberto. salesView: 'store' é a lista
// das contas; 'own' (Pedidos próprios) só existe no ERP aberto sozinho fora do modo consulta.
let salesView='own',storeSales=null,storeSalesQuery='',storeSalesOffset=0,storeSituation=[6];
const storeLabelPicks=new Map();
let storeSaleDetail=null;
// 08/12/2026 (Marco: "precisamos deixar que alterações aqui na info do pedido da venda seja permitido
// também"): o cliente e o endereço de entrega da janela da venda corrigidos à mão. Enquanto a pessoa
// digita, o que ela escreveu fica aqui (`de` diz de qual venda), para um redesenho da tela não apagar.
// Grava só na leitura do comprador que o ERP guarda (POST /api/erp-local/store-sales/comprador): nada
// vai ao Bling, à loja ou ao UpSeller, e a leitura seguinte da loja não desfaz.
let storeSaleEdit=null,storeSaleChanged=false;
const SALE_EDIT_FIELDS={buyer:[['name','Cliente',true],['document','CPF/CNPJ']],recipient:[['name','Nome',true],['postal_code','CEP'],['state','UF'],['city','Cidade'],['district','Bairro'],['street','Endereço',true],['number','Número'],['complement','Complemento'],['phone','Telefone']]};
// Quem corrige: o administrador e quem tem Expedição no ERP. Quem só acompanha (state.me.read_only) não
// vê o botão; sem saber quem é, vale a recusa do servidor.
const saleEditAllowed=()=>!state?.me||!state.me.read_only;
const saleEditKey=d=>[d.channel,d.store_id,d.number].join('|');
// Como a venda sai (Transportador › Logística), nas palavras da tela: a janela da venda e o painel do pedido (M-787).
const saleLogistica=texto=>String(texto||'').split(', ').map(v=>({MERCHANT:'Envio pelo vendedor',SELLER:'Envio pelo vendedor',FULFILLMENT:'Full (estoque na loja)',FULL:'Full (estoque na loja)',FBA:'Full (estoque na loja)',PLATFORM:'Full (estoque na loja)'}[v.toUpperCase()]||v)).join(', ');
function saleEditStart(d){
  storeSaleEdit={de:saleEditKey(d),buyer:{},recipient:{}};
  for(const side of ['buyer','recipient'])for(const [key] of SALE_EDIT_FIELDS[side])storeSaleEdit[side][key]=String((d[side]||{})[key]??'');
}
// M-773 (Prévia 144, 11/12/2026): o nome de cada canal (código → Nome) vem do cadastro Plataforma (M-756), pela função
// única do chrome.js: plataformaDoCadastro(código) ('' fora do cadastro) e nomePlataforma(código, padrão). Até 11/12 era
// a lista fixa channelNames (sem Netshoes nem Site; ML "Mercado Livre", TikTok "TikTok Shop"). Canal fora do cadastro
// continua com o código; o Serviço "Logística X" fica vazio para ele, como antes.
// Own simple marks in each marketplace's color, so the store reads at a glance like in Bling.
// The same marks DaVinci's Atendimento uses (AtendimentoIconePlataforma.vue), so the team sees
// the stores the way it already knows them; Mercado Livre is DaVinci's own logo image.
const T='font-family="Arial, Helvetica, sans-serif"';
const note='<path d="M12.6 3.6v11.9a3.3 3.3 0 1 1-3.3-3.3"/><path d="M12.6 3.6c.5 2.5 2.3 4.1 4.9 4.3"/>';
const square=(color,letter,size=14,y=17.2)=>`<rect x="2" y="2" width="20" height="20" rx="5" fill="${color}"/><text x="12" y="${y}" text-anchor="middle" font-size="${size}" font-weight="800" ${T} fill="#fff">${letter}</text>`;
const storeMarks={
  shopee:[`<path d="M8.2 7.6V6.6a3.8 3.8 0 0 1 7.6 0v1" fill="none" stroke="#EE4D2D" stroke-width="1.9" stroke-linecap="round"/><path d="M3.9 7.4h16.2l-1.05 12.5a2 2 0 0 1-2 1.85H6.95a2 2 0 0 1-2-1.85z" fill="#EE4D2D"/><text x="12" y="18.4" text-anchor="middle" font-size="10.5" font-weight="700" ${T} fill="#fff">S</text>`,'Shopee'],
  tiktok:[`<g fill="none" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round"><g stroke="#25F4EE" transform="translate(-0.9 -0.7)">${note}</g><g stroke="#FE2C55" transform="translate(0.9 0.7)">${note}</g><g stroke="#111">${note}</g></g>`,'TikTok'],
  ml:['<image href="'+erpAsset('logos/mercado-livre.png')+'" x="0" y="3.5" width="24" height="17" preserveAspectRatio="xMidYMid meet"/>','ML'],
  amazon:[`<text x="12" y="13.6" text-anchor="middle" font-size="14" font-weight="700" ${T} fill="#111">a</text><path d="M4.2 16.3c4.7 3 10.6 3 14.9.2" fill="none" stroke="#FF9900" stroke-width="1.9" stroke-linecap="round"/><path d="M16.5 15.1l2.8.9-.6 2.7" fill="none" stroke="#FF9900" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"/>`,'Amazon'],
  magalu:[square('#0086FF','M'),'Magalu'],
  carrefour:['<rect x="2" y="2" width="20" height="20" rx="5" fill="#fff" stroke="#E5E7EB" stroke-width="0.5"/><path d="M3.4 12 L10.6 4.6 H14.2 L8.6 12 L14.2 19.4 H10.6 Z" fill="#E30613"/><path d="M16 5.2 C12.7 7 11.1 9.3 11.1 12 C11.1 14.7 12.7 17 16 18.8 L21.2 12 Z" fill="#004E9F"/>','Carrefour'],
  netshoes:[square('#5C2D91','N'),'Netshoes'],
  temu:[square('#FB7701','T'),'Temu'],
  shein:[square('#111','S'),'Shein'],
  aliexpress:[square('#E62E04','Ae',10.5,16.3),'AliExpress'],
};
// M-773: a dica (title) e o aria-label são o Nome do cadastro pelo código (o 2º item de storeMarks, o nome da reserva
// da M-756, só enquanto o cadastro não chegou); desenho e cor iguais. Site e plataforma nova: o carrinho, com o Nome.
function storeMark(channel){
  const m=storeMarks[String(channel||'').toLowerCase()];
  if(!m)return `<span class="store-mark generic" title="${esc(nomePlataforma(channel,channel||'Conta'))}">${icon('cart')}</span>`;
  const nome=esc(nomePlataforma(channel,m[1]));
  return `<span class="store-mark" title="${nome}"><svg viewBox="0 0 24 24" role="img" aria-label="${nome}">${m[0]}</svg></span>`;
}
function firstSales(orders){const seen=new Map();for(const o of orders){const k=o.data.contact?.document||o.data.customer_name||'';if(k)seen.set(k,(seen.get(k)||0)+1);}return o=>{const k=o.data.contact?.document||o.data.customer_name||'';return k&&seen.get(k)===1;};}
function saleStoreCell(o,isFirst){const flex=o.data.fulfillment_mode==='flex'?'<span class="flex-pin" title="Flex">⚑</span>':'';return `${storeMark(o.data.channel)}<span class="sales-store-name" title="${esc(o.data.store||'')}">${copyText(o.data.external_id||'','número no marketplace')}</span>${flex}${isFirst(o)?'<span class="first-sale">1ª venda</span>':''}`;}
function salesTabs(){return `<div class="reference-tabs"><button type="button" class="${salesView==='own'?'active':''}" data-sales-view="own">Pedidos próprios</button><button type="button" class="${salesView==='store'?'active':''}" data-sales-view="store">Lidos das contas</button></div>`;}
// A lista das contas (barra, Layout, colunas, Excel) mora em pedidos2.js desde a M-176 (29/11/2026);
// os painéis de 480px (Situações do pedido e Pedido N), em pedidos2-paineis.js.
const situationTone={6:'open',9:'done',12:'cancel',15:'progress',21:'typing',83953:'done',83955:'cancel',83962:'warn',84680:'warn',83960:'warn',83966:'warn',84686:'cancel'};
function situationControl(o){
  const s=state.situations||{names:{},orders:{}},current=s.orders[o.id],label=current?s.names[String(current)]:'';
  return `<button type="button" class="situation-clock" data-occurrences="${esc(o.id)}" title="Ocorrências" aria-label="Ocorrências do pedido ${esc(o.data.external_id)}">${icon('clock')}</button>${label?`<span class="badge situation-badge"><span class="situation-dot tone-${situationTone[current]||'other'}"></span>${esc(label)}</span>`:badge(o.data.situation||o.status)}`;
}
let occurrenceView=null;
function occurrenceModal(){
  if(!occurrenceView)return '';
  const v=occurrenceView,s=state.situations||{names:{}},now=new Date(),pad=n=>String(n).padStart(2,'0');
  const today=`${now.getFullYear()}-${pad(now.getMonth()+1)}-${pad(now.getDate())}`,hour=`${pad(now.getHours())}:${pad(now.getMinutes())}`;
  const options=Object.entries(s.names).filter(([id])=>Number(id)===v.situation_id||!(s.inactive||[]).includes(id)).map(([id,name])=>`<option value="${esc(id)}" ${Number(id)===v.situation_id?'selected':''}>${esc(name)}</option>`).join('');
  const day=t=>new Intl.DateTimeFormat('pt-BR',{dateStyle:'short',timeZone:'America/Sao_Paulo'}).format(new Date(t)),time=t=>new Intl.DateTimeFormat('pt-BR',{timeStyle:'short',timeZone:'America/Sao_Paulo'}).format(new Date(t));
  const rows=v.items.map((x,i)=>`<tr><td><span class="occ-n">${i+2}</span></td><td>${esc(day(x.occurred_at))}</td><td>${esc(time(x.occurred_at))}</td><td>${esc(x.text)}</td><td>${esc(x.actor)}</td><td>${esc(x.situation)}</td><td><button type="button" class="occ-remove" data-occ-remove="${x.id}" aria-label="Excluir ocorrência">${icon('trash')}</button></td></tr>`).join('');
  return `<div class="occ-backdrop" data-occ-close><div class="occ-modal" role="dialog" aria-modal="true" aria-labelledby="occ-title"><div class="occ-head"><h2 id="occ-title">Ocorrências</h2><button type="button" class="occ-x" data-occ-close aria-label="Fechar">×</button></div><form id="occurrence-form"><table class="occ-table"><thead><tr><th></th><th>Data</th><th>Hora</th><th>Ocorrência</th><th>Usuário</th><th>Situação</th><th></th></tr></thead><tbody><tr class="occ-new"><td><span class="occ-n">1</span></td><td><input type="date" name="date" value="${today}" required aria-label="Data"></td><td><input name="time" value="${hour}" readonly aria-label="Hora"></td><td><input name="text" maxlength="500" aria-label="Ocorrência"></td><td>Você</td><td><select name="situation_id" aria-label="Situação">${options}</select></td><td><button class="occ-save" aria-label="Salvar ocorrência">${icon('check')}</button></td></tr>${rows}</tbody></table></form><div class="occ-foot"><button type="button" class="secondary" data-occ-close>Fechar</button></div></div></div>`;
}
async function openOccurrences(id){
  const r=await fetch(`/api/erp-local/orders/${encodeURIComponent(id)}/occurrences`);const reply=await r.json();
  if(!r.ok){message(reply.message||'Ocorrências indisponíveis.',true);return;}
  occurrenceView={id,...reply,situation_id:reply.situation_id??state.situations?.orders?.[id]??6};drawOccurrences();
}
function drawOccurrences(){document.getElementById('occ-root')?.remove();if(!occurrenceView)return;const root=document.createElement('div');root.id='occ-root';root.innerHTML=occurrenceModal();document.body.append(root);root.querySelector('[name=text]')?.focus();}
document.addEventListener('click',async e=>{
  const open=e.target.closest('[data-occurrences]');if(open){openOccurrences(open.dataset.occurrences);return;}
  if(e.target.matches('[data-occ-close]')||e.target.closest('.occ-x,.occ-foot [data-occ-close]')){occurrenceView=null;drawOccurrences();return;}
  const remove=e.target.closest('[data-occ-remove]');
  if(remove&&occurrenceView){const id=occurrenceView.id;const done=await command('order.occurrence.remove',{id,occurrence_id:Number(remove.dataset.occRemove)});if(done)openOccurrences(id);}
});
document.addEventListener('submit',async e=>{
  if(e.target.getAttribute('id')!=='occurrence-form'||!occurrenceView)return;
  e.preventDefault();const f=Object.fromEntries(new FormData(e.target)),id=occurrenceView.id;
  const done=await command('order.occurrence',{id,date:f.date,time:f.time,text:f.text,situation_id:Number(f.situation_id)});
  if(done)openOccurrences(id);
});
document.addEventListener('keydown',e=>{if(e.key==='Escape'&&occurrenceView){occurrenceView=null;drawOccurrences();}});
document.addEventListener('input',e=>{if(e.target.matches('.situation-filter')){const q=e.target.value.toLowerCase();e.target.closest('.situation-list').querySelectorAll('.situation-option').forEach(b=>{b.hidden=!b.dataset.name.includes(q);});}});
async function storePost(url,body){return fetch(url,{method:'POST',headers:{'X-ERP-Local':'1','Content-Type':'application/json'},body:JSON.stringify(body)});}
document.addEventListener('click',async e=>{
  if(e.target.closest('#sales-store-data')){
    const ids=(state.orders||[]).filter(o=>salesSelection.has(o.id)).map(o=>o.id);
    if(!ids.length){message('Selecione os pedidos.',true);return;}
    const r=await storePost('/api/erp-local/homolog/store-data',{ids}),reply=await r.json();
    message(r.ok?reply.message:(reply.message||'Não foi possível montar o que faria.'),!r.ok);
    if(r.ok)await refresh();
    return;
  }
  if(e.target.closest('#sales-transport-labels')){
    const items=(state.orders||[]).filter(o=>salesSelection.has(o.id)&&o.data.channel&&o.data.external_id).map(o=>({channel:o.data.channel,store:o.data.store,number:o.data.external_id}));
    if(!items.length){message('Selecione pedidos vindos das contas.',true);return;}
    const r=await storePost('/api/erp-local/store-sales/labels',{items});
    if(!r.ok){const reply=await r.json();message(reply.message||'Etiquetas indisponíveis.',true);return;}
    const url=URL.createObjectURL(await r.blob()),a=document.createElement('a');a.href=url;a.download='etiquetas.pdf';document.body.append(a);a.click();a.remove();
  }
  const t=e.target.closest('[data-tracking]');
  if(t){const r=await storePost('/api/erp-local/store-sales/tracking',JSON.parse(t.dataset.tracking));const reply=await r.json();message(r.ok?`Rastreio: ${reply.tracking_number||'ainda sem código'}${reply.status?' · '+reply.status:''}`:(reply.message||'Rastreio indisponível.'),!r.ok);if(page==='logistics'){storeObjects=null;render();}}
});
document.addEventListener('click',e=>{
  const set=e.target.closest('[data-set-situation]');if(set){set.closest('details')?.removeAttribute('open');command('order.compat_situation',{id:set.dataset.order,situation_id:Number(set.dataset.setSituation)});}
  const tab=e.target.closest('[data-sales-view]');if(tab){salesView=tab.dataset.salesView;storeSaleDetail=null;render();}
});

function salesMoreMenu(){
  const pick=(id,label,ok=true,why='')=>`<button type="button" class="rail-link" ${ok?`data-paper="${id}"`:`disabled title="${esc(why)}"`}>${label}</button>`;
  return `<h4>Gerar</h4>${pick('','NFC-es selecionadas',false,'NFC-e fica para a última etapa')}${pick('','Comprovantes selecionados',false,'Modelo de comprovante ainda pendente')}${pick('','Ordens de produção',false,'Produção própria ainda não usada nas contas')}<h4>Exportar</h4>${pick('sheet','Dados para planilha')}${pick('addresses','Endereços selecionados')}<a class="rail-link" href="/api/erp-local/orders.csv">Pedidos próprios (todos)</a><h4>Imprimir</h4>${pick('labels','Etiquetas selecionadas')}${pick('production','Relatório de produção')}${pick('declarations','Declarações de conteúdo')}<h4>Outras</h4>${pick('','Faturar pedidos selecionados',false,'Emissão própria de NF-e ainda em homologação')}`;
}
function paperPicks(){
  if(salesView==='store')return storeSaleDetail?[{channel:storeSaleDetail.channel,store:storeSaleDetail.store_id,number:storeSaleDetail.number}]:[...storeLabelPicks.values()];
  return (state.orders||[]).filter(o=>salesSelection.has(o.id)&&o.data.channel&&o.data.external_id).map(o=>({channel:o.data.channel,store:o.data.store,number:o.data.external_id}));
}
function storeSaleDetailPage(d){
  const f=(label,value,wide)=>`<div class="detail-field${wide?' wide':''}"><span>${label}</span><strong>${value===undefined||value===null||value===''?'—':esc(String(value))}</strong></div>`;
  const fc=(label,value,wide)=>`<div class="detail-field${wide?' wide':''}"><span>${label}</span><strong>${value===undefined||value===null||value===''?'—':copyText(String(value),label.toLowerCase())}</strong></div>`;
  const grid=fields=>`<div class="detail-grid">${fields.join('')}</div>`,r=d.recipient||{},b=d.buyer||{},money=v=>v===null||v===undefined?'—':brl(v).replace(/^R\$\s*/,'');
  const pickJson=esc(JSON.stringify({channel:d.channel,store:d.store_id,number:d.number}));
  if(storeSaleEdit&&storeSaleEdit.de!==saleEditKey(d))storeSaleEdit=null;
  const editing=!!storeSaleEdit;
  const fe=(side,[key,label,wide])=>`<label class="detail-field${wide?' wide':''}"><span>${label}</span><input type="text" name="${side}.${key}" value="${esc(storeSaleEdit[side][key])}" maxlength="120" autocomplete="off"></label>`;
  const edits=(d.edits||[]).map(x=>`${x.actor}, ${when(x.at)}: ${x.fields.join(', ')}`).join(' · ');
    const items=rowsHtml(d.items.map(i=>[esc(i.name||i.seller_sku||'Sem descrição')+(i.linked?'':' <span class="badge warn">sem vínculo</span>'),esc(i.sku||i.seller_sku||'—')+(i.lot_from_bling?' <span class="badge" title="Lote que está no Bling">lote do Bling</span>':''),'UN',esc(i.quantity||'—'),money(i.unit_price),money(i.total)]));
  return `<section class="panel sale-detail">${editing?'<form id="store-sale-buyer-form">':''}<div class="sale-detail-head"><button type="button" class="secondary" id="store-sale-back">Voltar</button><h2>Pedido de venda - ${esc(d.number)}</h2>${editing||!saleEditAllowed()?'':'<button type="button" class="secondary" id="store-sale-edit" title="Corrigir o cliente e o endereço de entrega desta venda. Fica guardado só aqui.">Alterar cliente e endereço</button>'}<span class="store-cell">${storeMark(d.channel)}${esc(d.store)}</span></div>
<h3>Dados do cliente</h3>${grid(editing?[...SALE_EDIT_FIELDS.buyer.map(x=>fe('buyer',x)),f('Conta',d.store),f('Situação na conta',d.status)]:[f('Cliente',b.name,true),f('CPF/CNPJ',b.document),f('Conta',d.store),f('Situação na conta',d.status)])}
<div class="reference-tabs"><button class="active">Itens do pedido de venda</button></div>${table(['Descrição','Código','Un','Quantidade','Preço un','Preço total'],items)}
<h3>Totais</h3>${grid([f('Nº de itens',d.item_count),f('Soma das quantidades',d.quantity_sum),f('Total dos itens',money(d.items_total)),f('Frete',d.freight===null?'—':money(d.freight)),f('Desconto',d.discount===null?'—':money(d.discount)),f('Total da venda',money(d.order_total))])}
<h3>Detalhes da venda</h3>${grid([fc('Número do pedido',d.number),f('Data da venda',d.created_at?d.created_at.slice(0,10).split('-').reverse().join('/'):''),fc('Número loja virtual',d.orders.join(', '),true),f('Origem canal venda',nomePlataforma(d.channel))])}
<h3>Transportador</h3>${grid([f('Logística',saleLogistica(d.fulfilled_by)),f('Serviço',plataformaDoCadastro(d.channel)?'Logística '+plataformaDoCadastro(d.channel):'')])}<div class="form-footer"><button type="button" class="secondary" data-tracking='${pickJson}'>Rastreio</button><button type="button" data-detail-label='${pickJson}'>Imprimir etiqueta</button></div>
<h3>Endereço de entrega</h3>${editing?grid(SALE_EDIT_FIELDS.recipient.map(x=>fe('recipient',x)))+'<div class="form-footer"><button type="button" class="secondary" id="store-sale-edit-cancel">Cancelar</button><button type="submit">Salvar</button></div>':grid([f('Nome',r.name,true),f('CEP',r.postal_code),f('UF',r.state),f('Cidade',r.city),f('Bairro',r.district),f('Endereço',r.street,true),f('Número',r.number),f('Complemento',r.complement),f('Telefone',r.phone)])}
<h3>Dados adicionais</h3>${grid([f('Comprador guardado em',d.captured_at?when(d.captured_at):''),f('O que falta na leitura',(d.missing||[]).join(', ')||'Nada',true),...(edits?[f('Corrigido à mão',edits,true)]:[])])}
<p class="source-line">${saleEditAllowed()?'O cliente e o endereço de entrega podem ser corrigidos aqui (Alterar cliente e endereço).':'O cliente e o endereço de entrega são corrigidos aqui por um administrador.'} A correção fica guardada só no DaVinci: a etiqueta e a nota que a loja ou o UpSeller emitem seguem com o dado da loja. Os itens e a situação mudam pelo painel do pedido, na lista. Valores, números e transporte vêm da loja.</p>${editing?'</form>':''}</section>`;
}
document.addEventListener('input',e=>{
  const field=e.target.closest?.('#store-sale-buyer-form input');if(!field||!storeSaleEdit)return;
  const [side,key]=field.name.split('.');if(storeSaleEdit[side]&&key in storeSaleEdit[side])storeSaleEdit[side][key]=field.value;
});
document.addEventListener('submit',async e=>{
  if(e.target.getAttribute('id')!=='store-sale-buyer-form'||!storeSaleEdit||!storeSaleDetail)return;
  e.preventDefault();
  const d=storeSaleDetail,button=e.target.querySelector('button[type=submit]');if(button)button.disabled=true;
  let r,reply;
  try{r=await storePost('/api/erp-local/store-sales/comprador',{channel:d.channel,store:d.store_id,number:d.number,buyer:storeSaleEdit.buyer,recipient:storeSaleEdit.recipient});reply=await r.json();}
  catch{r=null;reply={};}
  if(!r?.ok){if(button)button.disabled=false;message(reply.message||'Não foi possível guardar agora. Nada mudou.',true);return;}
  if(storeSaleDetail!==d)return;
  storeSaleDetail=reply;storeSaleEdit=null;if(reply.changed?.length)storeSaleChanged=true;render();
  message(reply.changed?.length?`Guardado: ${reply.changed.join(', ')}.${reply.missing?.length?' Ainda falta: '+reply.missing.join(', ')+'.':''}`:'Nada mudou.');
});
async function downloadBlob(r,name){const url=URL.createObjectURL(await r.blob()),a=document.createElement('a');a.href=url;a.download=name;document.body.append(a);a.click();a.remove();setTimeout(()=>URL.revokeObjectURL(url),5000);}
document.addEventListener('click',async e=>{
  const open=e.target.closest('[data-store-sale]');
  if(open){storeSaleEdit=null;const p=JSON.parse(open.dataset.storeSale);const r=await fetch(`/api/erp-local/store-sales/detail?channel=${encodeURIComponent(p.channel)}&store=${encodeURIComponent(p.store)}&number=${encodeURIComponent(p.number)}`);const reply=await r.json();if(!r.ok){message(reply.message||'Venda indisponível.',true);return;}storeSaleDetail=reply;render();window.scrollTo(0,0);}
  if(e.target.closest('#store-sale-back')){storeSaleDetail=null;storeSaleEdit=null;render();if(storeSaleChanged){storeSaleChanged=false;if(typeof pvRetry==='function')pvRetry();}}
  if(e.target.closest('#store-sale-edit')&&storeSaleDetail&&saleEditAllowed()){saleEditStart(storeSaleDetail);render();document.querySelector('#store-sale-buyer-form input')?.focus();}
  if(e.target.closest('#store-sale-edit-cancel')){storeSaleEdit=null;render();}
  const one=e.target.closest('[data-detail-label]');
  if(one){const r=await storePost('/api/erp-local/store-sales/labels',{items:[JSON.parse(one.dataset.detailLabel)]});if(!r.ok){const reply=await r.json();message(reply.message||'Etiqueta indisponível.',true);return;}if(Number(r.headers.get('X-Labels-Missing')||0)){message('Etiqueta ainda não disponível na conta.',true);return;}await downloadBlob(r,'etiqueta.pdf');}
  const paper=e.target.closest('[data-paper]');
  if(paper){
    const kind=paper.dataset.paper;
    if(kind==='labels'){document.getElementById(salesView==='store'?'store-labels-print':'sales-transport-labels')?.click();return;}
    const items=paperPicks();if(!items.length){message('Selecione vendas das contas.',true);return;}
    const file=kind==='sheet'||kind==='addresses',w=file?null:window.open('','_blank');
    const r=await storePost('/api/erp-local/store-sales/papers/'+kind,{items});
    if(!r.ok){w?.close();const reply=await r.json().catch(()=>({}));message(reply.message||'Documento indisponível.',true);return;}
    if(file){await downloadBlob(r,kind==='sheet'?'vendas.csv':'enderecos.csv');return;}
    const html=(await r.text()).replace('<meta charset="utf-8">',`<meta charset="utf-8"><base href="${location.origin}/">`);
    if(w){w.opener=null;w.document.open();w.document.write(html);w.document.close();return;}
    document.querySelector('.print-frame')?.remove();
    const frame=document.createElement('iframe');frame.className='print-frame';frame.title='Documento para impressão';frame.srcdoc=html;
    frame.addEventListener('load',()=>frame.contentWindow.print(),{once:true});document.body.append(frame);
  }
});

let logisticsView='objects',storeObjects=null,objectsStore='',objectsQuery='',objectsOffset=0,objectsLot='';
const objectPicks=new Map();
function logisticsTabs(){return `<div class="reference-tabs"><button type="button" class="${logisticsView==='objects'?'active':''}" data-logistics-view="objects">Objetos de postagem</button><button type="button" class="${logisticsView==='own'?'active':''}" data-logistics-view="own">Envios próprios</button></div>`;}
async function loadObjects(){
  const [channel,store]=objectsStore?objectsStore.split('|'):['',''];
  try{const r=await fetch(`/api/erp-local/store-objects?channel=${encodeURIComponent(channel)}&store=${encodeURIComponent(store)}&q=${encodeURIComponent(objectsQuery)}&offset=${objectsOffset}&limit=100&lot=${encodeURIComponent(objectsLot)}`);const reply=await r.json();if(!r.ok){message(reply.message||'Objetos indisponíveis.',true);return;}storeObjects=reply;if(page==='logistics'&&logisticsView==='objects')render();}catch{}
}
const objectTone={'Não postado':'warn','Postado':'progress','Entregue':'done','Cancelado':'cancel'};
function objectsPage(){
  if(!storeObjects){loadObjects();return logisticsTabs()+panel('Objetos de postagem','Carregando os objetos…','');}
  const v=storeObjects,visible=v.items.map(o=>o.channel+'|'+o.store_id+'|'+o.number);
  const select=`<label>Logística da conta<select id="objects-store"><option value="">Todas as contas</option>${v.stores.map(s=>`<option value="${esc(s.channel+'|'+s.store)}" ${objectsStore===s.channel+'|'+s.store?'selected':''}>${esc(nomePlataforma(s.channel)+' - '+s.name)}</option>`).join('')}</select></label>`;
  const search=`<form id="objects-search"><div class="forms">${select}<label>Pesquisar<input name="q" value="${esc(objectsQuery)}" placeholder="Número, cliente, conta ou etiqueta"></label><label>Lote de saída<select id="objects-lot"><option value="">Todos os lotes</option>${['ci','ra','sa','pi','sp','cd'].map(l=>`<option value="${l}" ${objectsLot===l?'selected':''}>.${l}${l==='sp'?' (São Bernardo)':l==='cd'?' (Centro de Distribuição)':''}</option>`).join('')}</select></label></div></form>`;
  const all=visible.length&&visible.every(k=>objectPicks.has(k));
  const rows=rowsHtml(v.items.map(o=>{const key=o.channel+'|'+o.store_id+'|'+o.number,pick=esc(JSON.stringify({channel:o.channel,store:o.store_id,number:o.number}));return [`<input type="checkbox" data-object-pick='${pick}' ${objectPicks.has(key)?'checked':''} aria-label="Selecionar ${esc(o.number)}">`,`${esc(o.number)} <span class="dim">(Venda)</span>`,'—',o.buyer?esc(o.buyer):'<span class="dim">Não guardado</span>',storeMark(o.channel)+esc(o.service)+(o.lots||[]).map(l=>`<span class="lot-pill">.${esc(l)}</span>`).join(''),o.tracking?esc(o.tracking):'<span class="dim">—</span>',`<span class="situation-badge"><span class="situation-dot tone-${objectTone[o.situation]||'other'}"></span>${esc(o.situation)}</span>`,`<span class="object-flags"><span class="${o.label_at?'flag-on':'flag-off'}" title="${o.label_at?'Etiqueta baixada em '+esc(when(o.label_at)):'Etiqueta não impressa'}">${icon('printer')}</span><button type="button" class="${o.tracking_at?'flag-on':'flag-off'}" data-tracking='${pick}' title="${o.tracking_at?'Rastreio lido da conta':'Código de rastreio não lido'}">${icon('truck')}</button></span>`];}));
  const pager=`<div class="form-footer"><span>${v.total?`${v.offset+1}–${Math.min(v.offset+100,v.total)} de ${v.total}`:'Nenhum objeto'}</span><button type="button" class="secondary" data-objects-page="-100" ${v.offset?'':'disabled'}>Anterior</button><button type="button" class="secondary" data-objects-page="100" ${v.offset+100<v.total?'':'disabled'}>Próxima</button></div>`;
  return logisticsTabs()+panel('Objetos de postagem','Vendas das contas na fase de envio e as que já têm etiqueta ou rastreio lidos. Só consulta: nada é enviado às contas.',`${search}${table([`<input type="checkbox" id="objects-all" ${all?'checked':''} aria-label="Selecionar objetos visíveis">`,'Número','Remessa','Cliente','Serviço','Etiqueta','Situação',''],rows)}${pager}`);
}
let blingObjects=null,blingLogistics='',blingObjectsQuery='',blingObjectsOffset=0,blingFrom='',blingTo='';
const blingTone={'Entregue':'done','Em andamento':'progress','Postada':'progress','Aguardando retirada':'progress','Agendamento programado':'progress','Disponível para envio':'progress','Etiqueta paga':'progress','Vinculado':'progress','Não postado':'warn','Aguardando disponibilidade':'warn','Não entregue':'cancel','Atrasado':'cancel','Suspenso':'cancel'};
function blingObjectsDays(){if(blingFrom)return;const day=d=>d.toISOString().slice(0,10),to=new Date(),from=new Date(to);from.setDate(from.getDate()-30);blingFrom=day(from);blingTo=day(to);}
async function loadBlingObjects(){
  blingObjectsDays();
  try{const r=await fetch(`/api/erp-local/bling-objects?logistics=${encodeURIComponent(blingLogistics)}&q=${encodeURIComponent(blingObjectsQuery)}&from=${blingFrom}&to=${blingTo}&offset=${blingObjectsOffset}&limit=100`);const reply=await r.json();if(!r.ok){message(reply.message||'Objetos indisponíveis.',true);return;}blingObjects=reply;if(page==='logistics')render();}catch{message('Objetos indisponíveis.',true);}
}
function blingObjectsPage(){
  if(!blingObjects){loadBlingObjects();return panel('Objetos de postagem','Carregando os objetos do Bling…','');}
  const v=blingObjects,c=v.copy;
  const select=`<label>Logística<select id="bling-objects-logistics"><option value="">Todas as logísticas</option>${v.logistics.map(l=>`<option value="${esc(l.id)}" ${blingLogistics===l.id?'selected':''}>${esc(l.name)} (${l.objects})</option>`).join('')}</select></label>`;
  const search=`<form id="bling-objects-search"><div class="forms">${select}<label>Pesquisar<input name="q" value="${esc(blingObjectsQuery)}" placeholder="Número, cliente ou etiqueta"></label><label>De<input type="date" name="from" value="${esc(blingFrom)}"></label><label>Até<input type="date" name="to" value="${esc(blingTo)}"></label><button>Filtrar</button></div></form>`;
  const rows=rowsHtml(v.items.map(o=>[`${esc(o.number)} <span class="dim">(Venda)</span>`,esc(o.remessa)||'<span class="dim">—</span>',o.client?esc(o.client):'<span class="dim">—</span>',esc(o.service),o.tracking?esc(o.tracking):'<span class="dim">—</span>',`<span class="situation-badge" title="${esc(o.description)}"><span class="situation-dot tone-${blingTone[o.situation]||'other'}"></span>${esc(o.situation)}</span>`]));
  const pager=`<div class="form-footer"><span>${v.total?`${v.offset+1}–${Math.min(v.offset+100,v.total)} de ${v.total}`:'Nenhum objeto'}</span><button type="button" class="secondary" data-bling-objects-page="-100" ${v.offset?'':'disabled'}>Anterior</button><button type="button" class="secondary" data-bling-objects-page="100" ${v.offset+100<v.total?'':'disabled'}>Próxima</button></div>`;
  const when=c?.taken_at?new Date(c.taken_at).toLocaleString('pt-BR',{dateStyle:'short',timeStyle:'short'}):'';
  const note=c?`Os mesmos objetos do Bling, lidos dele (só consulta; nada vai às contas). Última leitura ${esc(when)}${c.orders_missing?`; ainda faltam ${c.orders_missing} pedidos dos últimos 30 dias, lidos aos poucos para não atrasar o DaVinci`:''}. Na troca a tela passa a mostrar os objetos do próprio ERP.`:'A cópia dos objetos do Bling ainda não foi lida.';
  return panel('Objetos de postagem',note,`${search}${table(['Número','Remessa','Cliente','Serviço','Etiqueta','Situação'],rows||empty(6,'Nenhum objeto no período.'))}${pager}`);
}
function blingObjectsRail(){
  const own=blingObjects?.own_tracking||{},same=Object.values(own).reduce((n,x)=>n+x.same,0),all=Object.values(own).reduce((n,x)=>n+x.bling,0);
  return `<div class="rail-actions">${railButton('printer','Imprimir etiquetas','disabled title="Em consulta as etiquetas continuam saindo pelo DaVinci e pelo UpSeller"')}${railButton('file','DANFE Simplificado + Etiqueta de transporte','disabled title="As notas são do UpSeller e dos faturadores"')}${railButton('reload','Atualizar listagem','id="bling-objects-refresh"')}</div><div class="rail-info"><h3>Informações</h3><p>Quantidade de objeto</p><strong>${blingObjects?blingObjects.total:'…'}</strong>${all?`<p>Rastreio lido das contas igual ao do Bling</p><strong>${same} de ${all}</strong>`:''}</div>`;
}
document.addEventListener('change',e=>{if(e.target.id==='bling-objects-logistics'){blingLogistics=e.target.value;blingObjectsOffset=0;blingObjects=null;render();}});
document.addEventListener('submit',e=>{if(e.target.getAttribute('id')==='bling-objects-search'){e.preventDefault();const f=new FormData(e.target);blingObjectsQuery=String(f.get('q')||'');blingFrom=String(f.get('from')||'');blingTo=String(f.get('to')||'');blingObjectsOffset=0;blingObjects=null;render();}});
document.addEventListener('click',e=>{
  const step=e.target.closest('[data-bling-objects-page]');if(step){blingObjectsOffset=Math.max(0,blingObjectsOffset+Number(step.dataset.blingObjectsPage));blingObjects=null;render();}
  if(e.target.closest('#bling-objects-refresh')){blingObjects=null;render();}
});
function objectsRail(){
  if(state.consulta?.active)return blingObjectsRail();
  const n=objectPicks.size,off=n?'':'disabled';
  return `<div class="rail-actions">${railButton('printer','Imprimir etiquetas',`${off} id="objects-labels"`)}${railButton('file','DANFE Simplificado + Etiqueta de transporte','disabled title="Depende da NF-e própria, ainda em homologação"')}${railButton('truck','Sincronizar rastreamento em lote',`${off} id="objects-sync"`)}</div><div class="rail-info"><h3>Informações</h3><p>Quantidade de objeto</p><strong>${storeObjects?storeObjects.total:'…'}</strong><p>Não postados</p><strong>${storeObjects?storeObjects.pending:'…'}</strong><small>${n} selecionados</small></div>`;
}
document.addEventListener('change',e=>{
  const pick=e.target.closest('[data-object-pick]');
  if(pick){const o=JSON.parse(pick.dataset.objectPick),key=o.channel+'|'+o.store+'|'+o.number;pick.checked?objectPicks.set(key,o):objectPicks.delete(key);render();}
  if(e.target.id==='objects-all'&&storeObjects){for(const o of storeObjects.items){const key=o.channel+'|'+o.store_id+'|'+o.number;e.target.checked?objectPicks.set(key,{channel:o.channel,store:o.store_id,number:o.number}):objectPicks.delete(key);}render();}
  if(e.target.id==='objects-store'){objectsStore=e.target.value;objectsOffset=0;storeObjects=null;render();}
});
document.addEventListener('submit',e=>{if(e.target.getAttribute('id')==='objects-search'){e.preventDefault();objectsQuery=String(new FormData(e.target).get('q')||'');objectsOffset=0;storeObjects=null;render();}});
document.addEventListener('click',async e=>{
  const view=e.target.closest('[data-logistics-view]');if(view){logisticsView=view.dataset.logisticsView;render();}
  const step=e.target.closest('[data-objects-page]');if(step){objectsOffset=Math.max(0,objectsOffset+Number(step.dataset.objectsPage));storeObjects=null;render();}
  if(e.target.closest('#objects-labels')){
    const r=await storePost('/api/erp-local/store-sales/labels',{items:[...objectPicks.values()]});
    if(!r.ok){const reply=await r.json();message(reply.message||'Etiquetas indisponíveis.',true);return;}
    const missing=Number(r.headers.get('X-Labels-Missing')||0);await downloadBlob(r,'etiquetas.pdf');
    message(missing?`Etiquetas baixadas; ${missing} ainda não disponíveis na conta.`:'Etiquetas baixadas.');storeObjects=null;render();
  }
  if(e.target.closest('#objects-sync')){
    const picks=[...objectPicks.values()].slice(0,50);let ok=0,fail=0;
    for(const p of picks){const r=await storePost('/api/erp-local/store-sales/tracking',p);r.ok?ok++:fail++;}
    message(`Rastreio lido em ${ok} de ${picks.length} objetos${fail?`; ${fail} sem resposta da conta`:''}${objectPicks.size>50?' (máximo de 50 por vez)':''}.`,fail>0&&!ok);storeObjects=null;render();
  }
});


document.addEventListener('change',e=>{if(e.target.id==='objects-lot'){objectsLot=e.target.value;objectsOffset=0;storeObjects=null;render();}});
