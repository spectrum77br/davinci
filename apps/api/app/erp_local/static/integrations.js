'use strict';
let integrationQuery='', integrationTab='installed', selectedPolicy='', nativeOrderOffset=0;
// One store's direct reads and orders, asked when the store is opened (they are no longer in the
// page state). Kept a minute; an older copy is shown while a fresh one comes.
let nativeOrdersByStore={}, nativeOrdersLoading='';
function nativeOrdersFor(policy){
 if(state.native_orders)return state.native_orders;
 const key=JSON.stringify([policy.channel,policy.store]),kept=nativeOrdersByStore[key];
 if((!kept||Date.now()-kept.at>60000)&&nativeOrdersLoading!==key){
  nativeOrdersLoading=key;
  fetch('/api/erp-local/native-orders?'+new URLSearchParams({channel:policy.channel,store:policy.store}))
   .then(r=>r.ok?r.json():Promise.reject(new Error('leitura')))
   .then(data=>{nativeOrdersByStore[key]={at:Date.now(),data};})
   .catch(()=>{nativeOrdersByStore[key]={at:Date.now(),data:null,failed:true};})
   .finally(()=>{nativeOrdersLoading='';if(selectedPolicy===key)render();});
 }
 return kept?(kept.failed?{failed:true}:kept.data):null;
}
// M-781 (Prévia 144, 11/12/2026): o nome da plataforma no cartão, na Configuração e nos painéis das contas é o Nome do
// cadastro Plataforma (M-756), pela função única do chrome.js (nomePlataforma; fora do cadastro, o código cru). Até
// 11/12 era a lista fixa platformNames (9 plataformas, sem Netshoes e Site). A classe provider-<código> segue o código.
const profileState={shadow:'Vínculo identificado',identity_review:'Conferir vínculo com o Bling',inactive:'Inativa'};
const authorizationLabels={read_ok:'Leitura e identidade confirmadas',identity_review:'Leitura confirmada; conferir identidade',identity_mismatch:'Identidade divergente',shop_inactive:'Conta indisponível para operação',auth_denied:'Acesso recusado',rate_limited:'Limite de consultas',provider_unavailable:'Consulta indisponível',invalid_response:'Resposta não confirmada',credentials_missing:'Credenciais incompletas',configuration_missing:'Configuração a conferir',credential_unreadable:'Credenciais a conferir no servidor',partial_read:'Leitura parcial; conferir detalhes',not_run:'Não consultada nesta rodada'};
const nativePlatformNames={ml:'Mercado Livre Orders',amazon:'Amazon Orders 2026',shopee:'Shopee Open API v2',tiktok:'TikTok Shop Orders 202309',carrefour:'Carrefour · Mirakl OR11',magalu:'Magalu Orders v1',temu:'Temu · cópia do Bling'};
function nativeReadCoverage(read,successful,pages){
 if(!successful)return 'A consulta desta rodada não foi concluída.';
 if(read.coverage_scope==='bounded_unfiltered')return `${pages} página${pages===1?'':'s'} de uma amostra sem filtro de data. ${read.has_more?'Há outras páginas fora desta amostra.':'O canal não indicou outra página nesta leitura.'} A amostra não comprova cobertura de um período nem acompanhamento contínuo.`;
 return read.has_more?'Há outras páginas; esta amostra não cobre o período inteiro.':`${pages} página${pages===1?'':'s'} consultada${pages===1?'':'s'}; a conta não informou outra página neste período.`;
}
function authorizationCaption(data){const a=data.authorization_read;return a?`${a.current?'':'Conferência anterior · '}${authorizationLabels[a.state]||'Conferência pendente'}`:'Validação direta pendente';}
function authorizationDetail(data){
  const a=data.authorization_read;
  if(!a)return '<p class="source-line">A presença do cadastro não comprova autorização atual. A conferência direta ainda está pendente.</p>';
  return `<p class="source-line"><span class="badge ${a.current&&a.state==='read_ok'?'good':'warn'}">${esc(authorizationCaption(data))}</span> · ${when(a.checked_at)}${a.http_status?' · HTTP '+esc(a.http_status):''}</p><p class="source-line">${a.current?'Conferência recente com a mesma revisão do cadastro.':'Conferência anterior: a data ou a revisão do cadastro exige nova leitura.'} ${a.identity_match===true?'O identificador retornado corresponde à conta cadastrada.':a.identity_match===false?'O identificador retornado diverge do cadastro.':'Esta consulta não confirmou de forma independente a identidade da conta.'} Uma leitura não confirma permissões de estoque, pedidos, notas ou frete. Nenhum token foi renovado e nenhum envio às contas foi ativado.</p>`;
}
function nativeOrderItem(item,order){
 const identity=order.local_items?.find(i=>i.line_id===item.line_id);
 return `${item.quantity===null?'Quantidade a conferir ·':item.quantity+' ×'} ${esc(item.seller_sku||'SKU a conferir')}${item.quantity_review?'<small>Quantidade não informada nesta resposta; conferir antes de processar</small>':''}${item.composition_review?'<small>Composição especial do canal: conferir componentes</small>':''}${item.measurement_review?'<small>Unidade de medida do item a conferir</small>':''}${item.unit_price?'<small>Preço unitário retornado: '+(item.unit_price.currency==='BRL'?brl(item.unit_price.amount):esc(item.unit_price.amount+' '+item.unit_price.currency))+'</small>':''}${item.sale_price?'<small>Preço retornado: '+(item.sale_price.currency==='BRL'?brl(item.sale_price.amount):esc(item.sale_price.amount+' '+item.sale_price.currency))+'</small>':''}${item.quantity===0?'<small>Quantidade zero na conta: conferir item</small>':''}${identity?`<small>${identity.state==='matched'?'Vínculo exato: '+esc(identity.sku)+(identity.kind==='kit'?' · Kit':' · Produto físico'):identity.state==='ambiguous'?'Mais de um vínculo: conciliar':identity.state==='catalog_review'?'Catálogo pendente: '+esc(identity.sku):'Vínculo do anúncio nesta conta a conferir'}</small>`:''}`;
}
function nativeSourceNote(order){
 const r=order.source_reconciliation,tax=order.data.tax_mode!==undefined&&order.data.tax_mode!=='TAX_INCLUDED'?'<small class="native-origin-note warn">Modo fiscal dos valores retornados a conferir</small>':'';if(!r)return tax;
 const labels={source_unavailable:'Referência ainda não disponível',store_identity_review:'Conferir vínculo da conta com a origem',source_not_found:'Pedido ausente desta referência',source_ambiguous:'Mais de um pedido na origem: conciliar',group_identity_review:'Carrinho identificado na origem: conferir conjunto de vendas',source_items_review:'Itens da origem exigem conferência',listing_identity_review:'Identidade dos itens ainda pendente',composition_review:'Conferir composição especial do canal',measurement_review:'Unidade de medida a conferir',historical_lot_change:'Mesmo produto em lote histórico diferente: conciliar reservas',sku_difference:'SKU do pedido na origem difere do vínculo atual do anúncio',quantity_difference:'Quantidade difere da origem',quantity_review:'Quantidade nativa ainda em conferência',items_match:'Itens conferidos na referência'};
 return tax+`<small class="native-origin-note ${['historical_lot_change','sku_difference','quantity_difference','source_ambiguous'].includes(r.state)?'warn':''}">${esc(labels[r.state]||'Conferir origem')}${r.source_numbers.length?' · Bling '+r.source_numbers.map(esc).join(', '):''}${['historical_lot_change','sku_difference'].includes(r.state)?'<br>Origem: '+r.source_skus.map(esc).join(', '):''}${r.unit_line_count_matches===true?'<br>Contagem de linhas coincide; quantidade ainda não inferida':''}</small>`;
}
function nativeOrderDetail(policy){
 const native=nativeOrdersFor(policy);
 if(!native)return '<p class="source-line">Carregando os pedidos lidos desta conta…</p>';
 if(native.failed)return '<p class="source-line">Não foi possível ler os pedidos desta conta agora. Abra a conta de novo em instantes.</p>';
 const read=(native.accounts||[]).find(a=>a.integration_id===policy.store);
 if(!read)return '<p class="source-line">Leitura direta de pedidos ainda não conferida nesta conta.</p>';
 const orders=native.orders.filter(o=>o.store===policy.store&&o.channel===policy.channel);
 const offset=Math.min(nativeOrderOffset,Math.max(0,Math.floor((orders.length-1)/50)*50)), visible=orders.slice(offset,offset+50);
 const mapped=orders.flatMap(o=>o.local_items||[]), pending=mapped.filter(i=>i.state!=='matched').length;
 const successful=['read_ok','partial_read'].includes(read.state), pages=read.pages_read??(successful?1:0);
 const stamp=value=>value?when(value):'Não informado';
 const differences=orders.filter(o=>['historical_lot_change','sku_difference','quantity_difference'].includes(o.source_reconciliation?.state)).length;
 return `<h3>Pedidos lidos diretamente da conta</h3><p class="source-line">${esc(nativePlatformNames[read.platform]||'Leitura nativa')} · ${stamp(read.checked_at)} · ${read.state==='read_ok'?'Leitura de pedidos confirmada':esc(authorizationLabels[read.state]||'Leitura para conferência')}${read.http_status?' · HTTP '+esc(read.http_status):''}. ${nativeReadCoverage(read,successful,pages)}${read.coverage_review?' A contagem do canal exige conferência desta janela.':''}${read.outside_window_count?' A consulta retornou '+read.outside_window_count+' pedidos com atualização fora da janela; eles permanecem em conferência.':''}${read.identity_match===true?read.identity_basis==='server_daily_cache'?' Identidade baseada na verificação anterior de '+stamp(read.identity_checked_at)+'.':' Identidade da conta confirmada nesta consulta.':['carrefour','magalu'].includes(read.platform)?' Consulta restrita ao cadastro; conferência independente de identidade pendente.':''}${read.missing_details?' Pedidos sem detalhe retornado: '+read.missing_details+'. Conferir antes de processar.':''}</p><p class="source-line">${read.coverage_scope==='bounded_unfiltered'?'Sem janela de datas comprovada.':'Período consultado: '+stamp(read.date_from)+' até '+stamp(read.date_to)+'.'} ${read.orders?.length??0} pedidos nesta leitura · ${orders.length} pedidos preservados no histórico · ${pending} de ${mapped.length} itens com vínculo pendente. ${differences} pedidos com diferença de item ou lote na origem. A comparação usa conta e número externo exatos; não substitui o pedido histórico pelo vínculo atual do anúncio.</p>${table(['Pedido','Atualização','Situação na conta','Atendimento','Itens / SKU da conta','Valor retornado'],visible.map(o=>{const d=o.data;return `<tr><td>${esc(d.id)}${d.pack_id?'<small>Carrinho: '+esc(d.pack_id)+'</small>':''}${nativeSourceNote(o)}${o.revision_conflict?'<small>Versão divergente: conciliar</small>':''}${d.within_window===false?'<small>Atualização fora da janela</small>':''}</td><td>${stamp(d.updated_at)}</td><td>${esc(d.status)}</td><td>${d.fulfilled_by==='AMAZON'?'Amazon':d.fulfilled_by==='SHOPEE'?'Shopee':d.fulfilled_by==='TIKTOK'?'TikTok Shop':d.fulfilled_by==='MERCHANT'?'Vendedor':'Conferir'}</td><td>${d.items.map(i=>nativeOrderItem(i,o)).join('<br>')||'Sem itens retornados: conferir'}</td><td>${d.total?.currency==='BRL'?brl(d.total.amount):d.total?esc(d.total.amount+' '+d.total.currency):'Valor a conferir'}</td></tr>`;}).join('')||empty(6,'Nenhum pedido foi retornado nesta amostra.'))}<div class="table-footer"><span>${orders.length?offset+1:0}–${Math.min(offset+50,orders.length)} de ${orders.length} pedidos</span><div><button type="button" class="action" data-native-page="-1" ${offset===0?'disabled':''}>Anterior</button><button type="button" class="action" data-native-page="1" ${offset+50>=orders.length?'disabled':''}>Próxima</button></div></div><p class="source-line">Observações nativas preservadas para conciliação. Elas ainda não reservam peças nem lançam contas próprias. A identidade da conta, os preços, o histórico e a troca de controle precisam ser conferidos antes de ativar o processamento. Dados de comprador, endereço, pagamento, certificado e tokens não fazem parte desta projeção.</p>`;
}
function integrationPage(){
  const registry=state.integration_registry||{policies:[],unbound_profiles:[],observed_profiles:68};
  const policies=registry.policies.filter(p=>(p.data.name+' '+p.channel).toLowerCase().includes(integrationQuery.toLowerCase()));
  const selected=registry.policies.find(p=>JSON.stringify([p.channel,p.store])===selectedPolicy);
  const source=registry.unbound_profiles.filter(p=>(p.name+' '+p.bling_store_id).toLowerCase().includes(integrationQuery.toLowerCase()));
  // The week's sales Bling has for this store and how many the ERP read: the proof that the link works.
  const week=Object.fromEntries((state.bling_coverage?.stores||[]).filter(c=>c.store).map(c=>[c.store,c]));
  const weekLine=p=>{const c=week[p.store];if(!c)return '<small>Sem venda no Bling nesta semana</small>';return `<small><span class="badge ${c.missing?'warn':'good'}">${c.missing?`Faltam ${esc(c.missing)} de ${esc(c.bling)}`:`${esc(c.found)} de ${esc(c.bling)} vendas iguais ao Bling`}</span> na semana</small>`;};
  const cards=policies.map(p=>`<article class="integration-card"><span class="provider-avatar provider-${esc(p.channel)}">${esc(nomePlataforma(p.channel).slice(0,2))}</span><h3>${esc(p.data.name)}</h3><p>${esc(nomePlataforma(p.channel))}</p><span class="badge ${p.status==='shadow'?'good':'warn'}">${profileState[p.status]}</span>${weekLine(p)}<small>${p.data.credentials_present?'Cadastro de credenciais no servidor':'Credenciais a conferir'} · ${esc(authorizationCaption(p.data))}</small><button class="action" data-policy-select="${esc(JSON.stringify([p.channel,p.store]))}">${icon('settings')} Configuração</button></article>`).join('');
  const body=integrationTab==='installed'?`<div class="integration-cards">${cards||'<p class="muted">Prepare as configurações para cruzar as contas do Davinci com as lojas observadas no Bling.</p>'}</div>`:table(['Loja no Bling','Identificador','Importação automática observada','Estoque pelo Bling','Pendência'],source.map(p=>`<tr><td>${esc(p.name)}</td><td>${esc(p.bling_store_id)}</td><td>${p.automatic_orders?'Ativada':'Desativada'}</td><td>${p.source_stock_enabled?'Ativado':'Desativado'}</td><td>Conferir autorização própria e vínculo pelo identificador</td></tr>`).join('')||empty(5,'Nenhuma configuração sem correspondência nesta pesquisa.'));
  return `<div class="reference-tabs"><button data-integrations-tab="installed" class="${integrationTab==='installed'?'active':''}">Minhas instalações (${registry.policies.length})</button><button data-integrations-tab="unbound" class="${integrationTab==='unbound'?'active':''}">Pendências de vínculo (${registry.unbound_profiles.length})</button></div>${listToolbar('integration-query',integrationQuery,'Pesquise por conta ou integração')}<div class="form-footer"><span>${registry.observed_profiles} configurações do Bling observadas. Identidade por ID; credenciais permanecem no servidor. Publicação própria desligada.</span><button data-flow-action="prepare-policies">Preparar configurações locais</button></div>${body}${selected?policyDetail(selected):''}`;
}
function policyDetail(policy){
  const d=policy.data,p=d.source_profile,o=d.override;
  return panel(`Configuração · ${esc(d.name)}`,'Referência do Bling e regra própria são registradas separadamente. Não salva nem reautoriza a integração no Bling.',`<div class="reference-tabs"><span class="badge dim">${esc(nomePlataforma(policy.channel))}</span><span class="badge ${policy.status==='shadow'?'good':'warn'}">${profileState[policy.status]}</span></div><h3>Autenticação</h3><p class="source-line">${d.credentials_present?'Há cadastro de credenciais no servidor Davinci.':'O cadastro de credenciais precisa de conferência.'} Tokens e chaves não são copiados para esta tela.</p>${authorizationDetail(d)}<p class="source-line">Último teste registrado: ${d.last_test_at?when(d.last_test_at):'Não informado'} · validade informada: ${d.token_expires_at?when(d.token_expires_at):'Não informada'}. Envio próprio às contas desligado.</p><h3>Integração automática de pedidos</h3>${p?table(['Canal de venda','Importar como no Bling'],p.status_mapping.map(m=>`<tr><td>${esc(m.origem)}</td><td>${esc(m.bling)}</td></tr>`).join('')):'<p class="muted">Identidade ainda não conciliada pelo identificador. Nenhum vínculo é inferido pelo nome.</p>'}${nativeOrderDetail(policy)}<h3>Produtos e estoque</h3><p class="source-line">Estoque pelo Bling observado: ${d.source_stock_enabled===null?'Não conciliado':d.source_stock_enabled?'Ativado':'Desativado'} · Publicação própria: desligada.</p>${p?`<details><summary>Ver parâmetros observados</summary>${table(['Seção / opção','Valor observado'],Object.entries(p.parameters).map(([key,value])=>`<tr><td>${esc(key)}</td><td>${typeof value==='number'?value?'Ativado':'Desativado':esc(value)}</td></tr>`).join(''))}</details>`:''}<h3>Cancelamentos no nosso processamento</h3><p class="source-line">Regra observada: ${d.cancellation==='cancel'?'Cancelar localmente':'Manter para conferência'}. ${o?'Regra própria: '+(o.status==='active'?(o.cancellation==='cancel'?'cancelar localmente':'manter para conferência'):'origem mudou; revisar decisão')+'.':''} Isso não contrata frete nem altera o canal.</p>${policy.status==='shadow'?`<form id="policy-form"><input type="hidden" name="channel" value="${esc(policy.channel)}"><input type="hidden" name="store" value="${esc(policy.store)}"><div class="forms"><label>Regra própria<select name="cancellation"><option value="review" ${(o?.status==='active'?o.cancellation:d.cancellation)==='review'?'selected':''}>Manter para conferência</option><option value="cancel" ${(o?.status==='active'?o.cancellation:d.cancellation)==='cancel'?'selected':''}>Cancelar pedido reservado localmente</option></select></label><label>Motivo da decisão<input name="reason" required maxlength="120"></label></div><div class="form-footer"><span>Aplica-se somente à conta identificada na base própria. Alteração da origem exige nova conferência.</span><button>Salvar regra própria</button></div></form>`:''}`);
}
document.addEventListener('click',e=>{
  const tab=e.target.closest('[data-integrations-tab]'),selected=e.target.closest('[data-policy-select]');
  const nativePage=e.target.closest('[data-native-page]');
  if(nativePage){nativeOrderOffset=Math.max(0,nativeOrderOffset+Number(nativePage.dataset.nativePage)*50);render();}
  if(tab){integrationTab=tab.dataset.integrationsTab;render();}
  if(selected){selectedPolicy=selected.dataset.policySelect;nativeOrderOffset=0;render();document.querySelector('#policy-form')?.closest('.panel').scrollIntoView({behavior:'smooth'});}
});
document.addEventListener('submit',e=>{
  const id=e.target.getAttribute('id');
  if(id==='integration-query'){e.preventDefault();integrationQuery=String(new FormData(e.target).get('query'));render();}
  if(id==='policy-form'){e.preventDefault();command('channel.policy.override',Object.fromEntries(new FormData(e.target)));}
});
function blingEqualityPanel(){
  const c=state.bling_coverage;if(!c||!Array.isArray(c.stores))return '';
  const day=d=>d?String(d).split('-').reverse().slice(0,2).join('/'):'';
  const read=c.stores.filter(s=>s.channel),equal=read.filter(s=>!s.missing).length;
  const rows=c.stores.map(s=>{const [label,tone]=!s.channel?['Não lida pelo ERP','warn']:s.missing?[`Faltam ${s.missing}`,'warn']:['Igual ao Bling','good'];return `<tr><td>${esc(s.name||'—')}<small>${esc(plataformaDoCadastro(s.channel)||('Loja '+(s.bling_store||'')+' no Bling'))}</small></td><td><span class="badge ${tone}">${esc(label)}</span></td><td class="num">${esc(s.bling)}</td><td class="num">${esc(s.found)}</td><td class="num">${esc(s.missing)}</td><td>${esc(s.equal)} iguais${s.different?` · ${esc(s.different)} com total diferente`:''}</td></tr>`;}).join('');
  return panel('Contas: igual ao Bling?',`${equal} de ${read.length} contas lidas pelo ERP têm todas as vendas que o Bling tem de ${day(c.from)} a ${day(c.to)}. "Total diferente" é o valor da Shopee (D5); as contas sem cadastro no DaVinci o ERP não lê.`,table(['Conta','Situação','No Bling','No ERP','Faltando','Valor'],rows));
}
function ingestPanel(){
  const v=state.ingest||{accounts:[],runs:[]},on=v.accounts.filter(a=>a.enabled);
  const names=Object.fromEntries((state.bling_coverage?.stores||[]).filter(s=>s.store).map(s=>[s.store,s.name]));
  return panel('Recepção contínua de pedidos',on.length?`${on.length} contas ligadas.`:'Desligada em todas as contas. O motor está pronto e testado, mas nada lê as contas nem cria pedidos até a troca de autoridade autorizada.',table(['Conta','Situação','Cursor','Última leitura completa','Falhas'],v.accounts.map(a=>`<tr><td>${esc(names[a.store]||a.channel)}<small>${esc(nomePlataforma(a.channel))}${names[a.store]?'':' · '+esc(a.store)}</small></td><td>${a.enabled?'Ligada':'Desligada'}<small>${esc(a.last_state||'—')}</small></td><td>${a.cursor?when(a.cursor):'—'}</td><td>${a.last_ok_at?when(a.last_ok_at):'—'}</td><td>${esc(a.failures)}</td></tr>`).join('')||empty(5,'Nenhuma conta configurada para recepção.')));
}
// UpSeller (27/11/2026): Temu e o comprador da Amazon sem o Bling. O robô do outro PC manda a
// exportação a cada ~10 min (docs/robo-upseller); se ele parar, alguém importa a mesma planilha aqui.
const upsellerNames={temu:'Temu',amazon:'Amazon',shein:'Shein',aliexpress:'AliExpress',shopee:'Shopee (Eron, Sal MG)',ml:'Mercado Livre (Eron 2)'};
function upsellerPanel(){
  const last=state.upseller_imports||{};
  const rows=Object.keys(upsellerNames).map(p=>{
    const s=last[p];
    if(!s)return `<tr><td>${upsellerNames[p]}</td><td><span class="badge warn">Nunca importado</span></td><td>—</td><td>—</td></tr>`;
    const at=s.importado_em||s.at,late=Date.now()-new Date(at).getTime()>30*60*1000;
    const done=s.rodada_vazia?'Sem pedidos na janela (o robô conferiu)':[`${s.pedidos} pedidos`,s.novos?`${s.novos} novos`:'',s.atualizados?`${s.atualizados} atualizados`:'',s.conferidos?`${s.conferidos} conferidos com o Bling`:'',s.compradores?`${s.compradores} compradores`:'',s.compradores_conferidos?`${s.compradores_conferidos} compradores conferidos`:''].filter(Boolean).join(' · ');
    const n=k=>s[k+'_total']??(s[k]||[]).length;
    const issues=[...(s.sem_loja||[]).map(x=>'Conta sem cadastro: '+x),n('divergencias')?`${n('divergencias')} pedidos diferentes do Bling`:'',n('compradores_divergentes')?`${n('compradores_divergentes')} compradores diferentes do Bling`:'',n('sem_endereco_completo')?`${n('sem_endereco_completo')} com endereço a conferir`:''].filter(Boolean);
    return `<tr><td>${upsellerNames[p]}</td><td><span class="badge ${late?'warn':'good'}">${late?'Atrasado':'Em dia'}</span><small>${esc(when(at))}</small></td><td>${esc(done)}</td><td>${issues.length?esc(issues.join(' · ')):'—'}</td></tr>`;
  }).join('');
  const form=`<form id="upseller-import" class="forms"><label>Plataforma<select name="plataforma"><option value="temu">Temu</option><option value="amazon">Amazon</option><option value="shein">Shein</option><option value="aliexpress">AliExpress</option></select></label><label>Planilha exportada do UpSeller<input type="file" name="arquivo" accept=".xlsx" required></label><button>Importar planilha do UpSeller</button></form>`;
  return panel('UpSeller: Temu, Shein, AliExpress e compradores da Amazon','O robô do outro PC manda a exportação do UpSeller a cada 10 minutos. "Atrasado": mais de 30 minutos sem importar. Se o robô parar, exporte no UpSeller (Exportar › Pedidos, com Comprador, Envio e Nota Fiscal) e importe aqui.',table(['Plataforma','Última importação','Resultado','Atenção'],rows)+form);
}
document.addEventListener('submit',async e=>{
  if(e.target.getAttribute('id')!=='upseller-import')return;
  e.preventDefault();
  const form=e.target,button=form.querySelector('button');button.disabled=true;
  message('Importando a planilha do UpSeller…');
  try{
    const response=await fetch('/api/erp-local/upseller-import',{method:'POST',headers:{'X-ERP-Local':'1'},body:new FormData(form)});
    const result=await response.json();
    if(!response.ok)throw new Error(result.message||'A importação não foi feita.');
    await refresh();
    message(`UpSeller: ${result.pedidos} pedidos, ${result.novos} novos, ${result.atualizados} atualizados, ${result.compradores} compradores.`);
  }catch(err){message(err.message,true);}finally{button.disabled=false;}
});
function integrationsWithIngest(){return (window.erpConsulta?.active?blingEqualityPanel():'')+upsellerPanel()+integrationPage()+ingestPanel();}
