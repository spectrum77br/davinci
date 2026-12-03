// Actual browser script in an isolated DOM; no Chrome control or HTTP calls.
const {test,afterEach} = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const {createRequire} = require('node:module');
const {randomUUID} = require('node:crypto');
const webRequire = createRequire(path.resolve(__dirname,'../../web/package.json'));
const {JSDOM} = webRequire('jsdom');
const assets = path.resolve(__dirname,'../app/erp_local/static');
const activeDOMs=new Set();
afterEach(()=>{for(const dom of activeDOMs)dom.window.close();activeDOMs.clear();});

const ownOrder=(id,store,status='reserved')=>({id,status,data:{external_id:id,channel:'Teste local',store,depot:'geral',total:'10.00',created_at:'2026-11-05T12:00:00Z',items:[{sku:'demo.aparelho',quantity:'1',unit_price:'10.00'}],requirements:{'demo.aparelho':'1.000'}}});

test('homologation: "Enviar dados para loja virtual" asks what would be sent, outside it stays off',async()=>{
  const {dom,document:d,requests}=await setup({homolog:{started_at:'2026-11-10T18:13:20+00:00'},orders:[ownOrder('P1','A'),ownOrder('P2','B')]});
  const sent=[];const plain=dom.window.fetch;
  dom.window.fetch=async (url,options)=>{if(String(url).includes('/homolog/store-data')){sent.push(JSON.parse(options.body));return {ok:true,status:200,json:async()=>({would:true,plans:[],message:'O que faria: 1 pedido(s) em O que faria; nada foi enviado à conta.'})};}return plain(url,options);};
  d.querySelector('nav [data-page=orders]').click();
  const button=d.getElementById('sales-store-data');
  assert.ok(button&&button.disabled);
  const box=d.querySelector('[data-sales-select="P2"]')||d.querySelectorAll('[data-sales-select]')[1];
  box.checked=true;box.dispatchEvent(new dom.window.Event('change',{bubbles:true}));
  d.getElementById('sales-store-data').click();
  await new Promise(r=>setTimeout(r,10));
  assert.equal(sent.length,1);assert.equal(sent[0].ids.length,1);
  assert.match(d.getElementById('notice').textContent,/nada foi enviado à conta/);
  assert.equal(requests.length,0);
  const off=await setup({orders:[ownOrder('P1','A')]});
  off.document.querySelector('nav [data-page=orders]').click();
  assert.equal(off.document.getElementById('sales-store-data'),null);
});

test('sales filters keep accounts separate and batch contains only selected own orders',async()=>{
  const {dom,document:d,requests}=await setup({orders:[ownOrder('P1','A'),ownOrder('P2','B'),ownOrder('P3','A','cancelled')]});
  d.querySelector('nav [data-page=orders]').click();
  d.querySelector('#sales-filter [name=store]').value=JSON.stringify(['Teste local','A']);
  d.querySelector('#sales-filter [name=status]').value='reserved';
  d.querySelector('#sales-filter').dispatchEvent(new dom.window.Event('submit',{bubbles:true,cancelable:true}));
  assert.equal(d.querySelectorAll('[data-sales-select]').length,1);
  d.querySelector('#sales-all').checked=true;
  d.querySelector('#sales-all').dispatchEvent(new dom.window.Event('change',{bubbles:true}));
  d.querySelector('[data-sales-batch=prepare]').click();
  await new Promise(r=>setImmediate(r));
  assert.equal(requests.length,1);
  assert.equal(requests[0].kind,'orders.batch');
  assert.deepEqual(requests[0].payload.ids,['P1']);
  dom.window.close();
});

test('shipping scan and volume closure never send a dispatch command implicitly',async()=>{
  const o=ownOrder('P1','A');
  const s={id:o.id,stage:'picking',data:{...o.data,service:'Entrega local de teste',cycle:1,packages:[]},scanned:{}};
  const {dom,document:d,requests}=await setup({orders:[o],logistics:{shipments:[s],labels:[],manifests:[],tracking_events:[]}});
  d.querySelector('nav [data-page=logistics]').click();d.querySelector('[data-logistics-view=own]').click();
  d.querySelector('#shipping-scan [name=sku]').value='demo.aparelho';
  d.querySelector('#shipping-scan').dispatchEvent(new dom.window.Event('submit',{bubbles:true,cancelable:true}));
  await new Promise(r=>setImmediate(r));
  assert.equal(requests[0].kind,'logistics.scan');
  assert.equal(requests[0].payload.id,'P1');
  for(const k of ['weight_kg','height_cm','width_cm','length_cm'])d.querySelector(`#shipping-pack [name=${k}]`).value='1';
  d.querySelector('#shipping-pack').dispatchEvent(new dom.window.Event('submit',{bubbles:true,cancelable:true}));
  await new Promise(r=>setImmediate(r));
  assert.equal(requests[1].kind,'logistics.pack');
  assert.deepEqual(requests[1].payload.packages[0].items,[{sku:'demo.aparelho',quantity:'1.000'}]);
  assert.ok(!requests.some(r=>r.kind.includes('dispatch')||r.kind.startsWith('fiscal')));
  dom.window.close();
});

test('reset conference button does not also submit the scan form',async()=>{
  const o=ownOrder('P1','A');
  const {dom,document:d,requests}=await setup({orders:[o],logistics:{shipments:[{id:o.id,stage:'picking',data:{...o.data,cycle:1,service:'Teste',packages:[]},scanned:{}}],manifests:[],labels:[],tracking_events:[]}});
  d.querySelector('nav [data-page=logistics]').click();d.querySelector('[data-logistics-view=own]').click();
  d.querySelector('[data-command="logistics.reset"]').click();
  await new Promise(r=>setImmediate(r));
  assert.deepEqual(requests.map(r=>r.kind),['logistics.reset']);
  dom.window.close();
});

test('integration rule submission targets only the selected exact account and never publishes',async()=>{
  const p={channel:'ml',store:'account-a',status:'shadow',data:{name:'Loja <img src=x>',platform:'ml',credentials_present:true,last_test_at:null,token_expires_at:null,cancellation:'review',source_stock_enabled:false,source_profile:{status_mapping:[{origem:'Cancelado',bling:'Verificar Cancelamento'}],parameters:{'Produtos / Atualizar o estoque':0}}}};
  const {dom,document:d,requests}=await setup({integration_registry:{policies:[p],unbound_profiles:[],observed_profiles:68}});
  dom.window.HTMLElement.prototype.scrollIntoView=()=>{};
  d.querySelector('nav [data-page=integrations]').click();
  d.querySelector('[data-policy-select]').click();
  const form=d.querySelector('#policy-form');
  form.querySelector('[name=cancellation]').value='cancel';form.querySelector('[name=reason]').value='Decisão local de teste';
  form.dispatchEvent(new dom.window.Event('submit',{bubbles:true,cancelable:true}));
  await new Promise(r=>setImmediate(r));
  assert.deepEqual(requests.map(r=>r.kind),['channel.policy.override']);
  assert.equal(requests[0].payload.store,'account-a');
  assert.equal(requests[0].payload.cancellation,'cancel');
  assert.equal(d.querySelectorAll('main img').length,0);
  assert.match(d.querySelector('main').textContent,/Validação direta pendente/);
  dom.window.close();
});

test('UpSeller: the last import of Temu and Amazon shows late or on time, and the manual import sends the spreadsheet',async()=>{
  const now=new Date().toISOString(),old=new Date(Date.now()-45*60*1000).toISOString();
  const {dom,document:d}=await setup({upseller_imports:{
    temu:{at:now,importado_em:now,pedidos:9,novos:2,atualizados:1,conferidos:6,compradores:2,compradores_conferidos:7,divergencias:[{pedido:'PO-029-1',campos:['itens']}],compradores_divergentes:[],sem_loja:[],sem_endereco_completo:[]},
    amazon:{at:old,importado_em:old,pedidos:30,novos:0,atualizados:0,conferidos:0,compradores:5,compradores_conferidos:25,divergencias:[],compradores_divergentes:[],sem_loja:['Amazon Nova'],sem_endereco_completo:['701-1']},
    shopee:{at:now,importado_em:now,pedidos:0,rodada_vazia:true,novos:0,atualizados:0,conferidos:0,compradores:0,compradores_conferidos:0,divergencias:[],compradores_divergentes:[],sem_loja:[],sem_endereco_completo:[]},
  }});
  d.querySelector('nav [data-page=integrations]').click();
  const panel=[...d.querySelectorAll('section.panel')].find(p=>p.textContent.includes('UpSeller: Temu, Shein, AliExpress e compradores da Amazon'));
  assert.ok(panel,'painel do UpSeller em Integrações');
  const rows=[...panel.querySelectorAll('tbody tr')].map(tr=>tr.textContent);
  assert.match(rows[0],/Temu.*Em dia.*9 pedidos · 2 novos · 1 atualizados · 6 conferidos com o Bling.*1 pedidos diferentes do Bling/);
  assert.match(rows[1],/Amazon.*Atrasado.*Conta sem cadastro: Amazon Nova · 1 com endereço a conferir/);
  assert.match(rows[2],/Shein.*Nunca importado/);
  assert.match(rows[4],/Shopee \(Eron, Sal MG\).*Em dia.*Sem pedidos na janela/);
  const sent=[];
  dom.window.fetch=async (url,options)=>{
    if(options?.method==='POST'){sent.push({url,options});return {ok:true,status:200,json:async()=>({pedidos:3,novos:1,atualizados:0,compradores:1})};}
    return {ok:true,status:200,json:async()=>({products:[],deposits:[],orders:[],purchases:[],movements:[],events:[],accounts:[]})};
  };
  const form=d.querySelector('#upseller-import');
  form.querySelector('[name=plataforma]').value='amazon';
  form.dispatchEvent(new dom.window.Event('submit',{bubbles:true,cancelable:true}));
  await new Promise(r=>setTimeout(r,20));
  assert.equal(sent.length,1);
  assert.equal(sent[0].url,'/api/erp-local/upseller-import');
  assert.equal(sent[0].options.headers['X-ERP-Local'],'1');
  assert.equal(sent[0].options.body.get('plataforma'),'amazon');
  assert.match(d.getElementById('notice').textContent,/UpSeller: 3 pedidos, 1 novos/);
  dom.window.close();
});

// before(window) (M-300): roda antes dos scripts — o que a sessão do navegador já guardava (ex.: o F5).
// window.__erp(código) (M-300): lê o estado de dentro das telas (o let/const do topo dos arquivos não
// aparece num window.eval de fora).
async function setup(overrides={},address='http://127.0.0.1:8765',{before}={}) {
  const dom = new JSDOM(fs.readFileSync(path.join(assets,'index.html'),'utf8'), {
    url:address,runScripts:'outside-only',
  });
  if(before)before(dom.window);
  const requests=[];
  activeDOMs.add(dom);
  dom.window.crypto.randomUUID=randomUUID;
  const product={sku:'demo.aparelho',name:'Aparelho <img src=x onerror=alert(1)>',kind:'simple',components:[],balances:[{depot:'geral',physical:'8',reserved:'0',available:'8'}]};
  const snapshot={products:[product],deposits:[{id:'geral',name:'Geral'}],orders:[],purchases:[],movements:[],events:[],accounts:[],...overrides};
  dom.window.fetch=async (url,options)=>{
    // M-74: o cadastro do produto lê a Margem mín/DUIMP do DaVinci; sem resposta, os campos ficam travados.
    if(String(url).startsWith('/api/produto-regras/'))return {ok:false,status:503,json:async()=>({})};
    // M-126: os quadros Fotos medidas / Fotos salvado também vêm do DaVinci; sem ele, "—".
    if(String(url).startsWith('/api/produto-midias/'))return {ok:false,status:503,json:async()=>({})};
    assert.ok(url.startsWith('/api/erp-local/'));
    if(options?.method==='POST')requests.push(JSON.parse(options.body));
    return {ok:true,status:200,json:async()=>options?.method==='POST'?(url.endsWith('/price-preview')?snapshot.price_preview:{replayed:false}):url.includes('/reference/')?{items:[],total:0,offset:0,limit:50}:snapshot};
  };
  dom.window.eval(fs.readFileSync(path.join(assets,'nivel.js'),'utf8')+'\n'+fs.readFileSync(path.join(assets,'consulta.js'),'utf8')+'\n'+fs.readFileSync(path.join(assets,'chrome.js'),'utf8')+'\n'+fs.readFileSync(path.join(assets,'operations.js'),'utf8')+'\n'+fs.readFileSync(path.join(assets,'fulfillment.js'),'utf8')+'\n'+fs.readFileSync(path.join(assets,'product-number.js'),'utf8')+'\n'+fs.readFileSync(path.join(assets,'catalog.js'),'utf8')+'\n'+fs.readFileSync(path.join(assets,'integrations.js'),'utf8')+'\n'+fs.readFileSync(path.join(assets,'contacts.js'),'utf8')+'\n'+fs.readFileSync(path.join(assets,'returns.js'),'utf8')+'\n'+fs.readFileSync(path.join(assets,'deposits.js'),'utf8')+'\n'+fs.readFileSync(path.join(assets,'sellers.js'),'utf8')+'\n'+fs.readFileSync(path.join(assets,'inventory.js'),'utf8')+'\n'+fs.readFileSync(path.join(assets,'product-characteristics.js'),'utf8')+'\n'+fs.readFileSync(path.join(assets,'product-details.js'),'utf8')+'\n'+fs.readFileSync(path.join(assets,'product-title.js'),'utf8')+'\n'+fs.readFileSync(path.join(assets,'product-list.js'),'utf8')+'\n'+fs.readFileSync(path.join(assets,'listings-tab.js'),'utf8')+'\n'+fs.readFileSync(path.join(assets,'produto-anuncio.js'),'utf8')+'\n'+fs.readFileSync(path.join(assets,'xlsx.js'),'utf8')+'\n'+fs.readFileSync(path.join(assets,'product-stock.js'),'utf8')+'\n'+fs.readFileSync(path.join(assets,'price-lists.js'),'utf8')+'\n'+fs.readFileSync(path.join(assets,'categories.js'),'utf8')+'\n'+fs.readFileSync(path.join(assets,'production.js'),'utf8')+'\n'+fs.readFileSync(path.join(assets,'payment-methods.js'),'utf8')+'\n'+fs.readFileSync(path.join(assets,'cash-register.js'),'utf8')+'\n'+fs.readFileSync(path.join(assets,'pos.js'),'utf8')+'\n'+fs.readFileSync(path.join(assets,'proposals.js'),'utf8')+'\n'+fs.readFileSync(path.join(assets,'sales-form.js'),'utf8')+'\n'+fs.readFileSync(path.join(assets,'access.js'),'utf8')+'\n'+fs.readFileSync(path.join(assets,'inbound.js'),'utf8')+'\n'+fs.readFileSync(path.join(assets,'tax-guides.js'),'utf8')+'\n'+fs.readFileSync(path.join(assets,'companies.js'),'utf8')+'\n'+fs.readFileSync(path.join(assets,'store-sales.js'),'utf8')+'\n'+fs.readFileSync(path.join(assets,'pedidos2.js'),'utf8')+'\n'+fs.readFileSync(path.join(assets,'pedidos2-paineis.js'),'utf8')+'\n'+fs.readFileSync(path.join(assets,'app.js'),'utf8')+'\n'+fs.readFileSync(path.join(assets,'navigation.js'),'utf8')+'\n;window.__erp=code=>eval(code);');
  await new Promise(r=>setImmediate(r));
  return {dom,requests,document:dom.window.document};
}

// M-362 (03/12/2026): no cadastro do produto quem salva é o Fechar, e só com mudança. `mexe`: muda o Nome antes.
const fecharCadastro=(d,{mexe=false}={})=>{if(mexe)d.querySelector('#product-edit-form [name=name]').value+=' 2';d.getElementById('product-edit-cancel').click();};
// O aviso sob o Fechar; e se há mudança por salvar no cadastro aberto.
const avisoM362=d=>d.getElementById('product-edit-aviso')?.textContent??'';
const mudouM362=e=>e.dom.window.__erp('p2Dirty()');

test('simple product submission preserves the typed SKU despite hidden component selects',async()=>{
  const {dom,document:d,requests}=await setup();
  d.querySelector('nav [data-page=products]').click();
  d.querySelector('[name=product_sku]').value='new.sku';
  d.querySelector('[name=name]').value='New product';
  d.querySelector('#product-form').dispatchEvent(new dom.window.Event('submit',{bubbles:true,cancelable:true}));
  await new Promise(r=>setImmediate(r));
  assert.equal(requests[0].kind,'product.create');
  assert.equal(requests[0].payload.sku,'new.sku');
  assert.deepEqual(requests[0].payload.components,[]);
  dom.window.close();
});

test('kit submission keeps parent SKU separate from component SKU and quantity',async()=>{
  const {dom,document:d,requests}=await setup();
  d.querySelector('nav [data-page=products]').click();
  d.querySelector('[name=product_sku]').value='new.kit';
  d.querySelector('[name=name]').value='New kit';
  d.querySelector('#product-kind').value='kit';
  d.querySelector('[data-items] [name=quantity]').value='2';
  d.querySelector('#product-form').dispatchEvent(new dom.window.Event('submit',{bubbles:true,cancelable:true}));
  await new Promise(r=>setImmediate(r));
  assert.equal(requests[0].payload.sku,'new.kit');
  assert.deepEqual(requests[0].payload.components,[{sku:'demo.aparelho',quantity:'2'}]);
  dom.window.close();
});

test('the ERP opens on Comece aqui with the video and the written guide',async()=>{
  const {dom,document:d}=await setup();
  assert.equal(d.querySelector('nav [data-page].active').dataset.page,'inicio');
  assert.equal(d.querySelector('.guide-video video').getAttribute('src'),'/assets/como-usar.mp4');
  assert.equal(d.querySelector('.guide-video track').getAttribute('srclang'),'pt-BR');
  assert.ok(d.querySelectorAll('.guide-step').length>=8);
  d.querySelector('.guide-step [data-page=products]').click();
  assert.equal(d.querySelector('nav [data-page].active').dataset.page,'products');
  dom.window.close();
});

test('catalog labels are rendered as text rather than executable markup',async()=>{
  const {dom,document:d}=await setup();
  d.querySelector('nav [data-page=overview]').click();
  assert.equal(d.querySelectorAll('main img').length,0);
  assert.ok(d.querySelector('main').textContent.includes('<img src=x onerror=alert(1)>'));
  dom.window.close();
});

test('purchase submission keeps all rows and emits only a create command',async()=>{
  const {dom,document:d,requests}=await setup();
  d.querySelector('nav [data-page=purchases]').click();
  d.querySelector('[data-add-item]').click();
  const quantities=d.querySelectorAll('[data-items] [name=quantity]');
  quantities[0].value='2';quantities[1].value='3';
  d.querySelector('#purchase-form').dispatchEvent(new dom.window.Event('submit',{bubbles:true,cancelable:true}));
  await new Promise(r=>setImmediate(r));
  assert.equal(requests.length,1);
  assert.equal(requests[0].kind,'purchase.create');
  assert.deepEqual(requests[0].payload.items.map(i=>i.quantity),['2','3']);
  dom.window.close();
});

test('real opening catalog is clearly presented as our own working database',async()=>{
  const {dom,document:d}=await setup({catalog_import:{active_products:1,kits:0,products:1,
    known_stock:1,unknown_stock:0,issues:[],loaded_at:'2026-11-05T14:00:00+00:00'}});
  d.querySelector('nav [data-page=overview]').click();
  assert.match(d.getElementById('environment').textContent,/NÚCLEO PRÓPRIO/);
  assert.match(d.querySelector('main').textContent,/não as sobrescreve/);
  dom.window.close();
});

test('large working catalogs are paginated rather than rendered in full',async()=>{
  const products=Array.from({length:125},(_,i)=>({sku:'item.'+i,name:'Product '+i,kind:'simple',components:[],balances:[]}));
  const {dom,document:d}=await setup({products});
  d.querySelector('nav [data-page=products]').click();
  assert.equal(d.querySelectorAll('table tbody tr').length,100);
  d.querySelector('[data-catalog-offset="100"]').click();
  assert.equal(d.querySelectorAll('table tbody tr').length,25);
  dom.window.close();
});

test('reference navigation remains a separate read view with no working commands',async()=>{
  const {dom,document:d,requests}=await setup({reference:{configured:false,snapshot:{
    captured_at:'2026-11-05T14:00:00+00:00',active_products:1,counts:{products:1,components:0,orders:0,links:0,integrations:0,stores:0},
    coverage:{orders_window_days:30,orders_eligible:0,links_total:0}}}});
  d.querySelector('nav [data-page=reference]').click();
  await new Promise(r=>setImmediate(r));
  assert.match(d.getElementById('environment').textContent,/REFERÊNCIA REAL/);
  assert.equal(d.querySelectorAll('[data-command]').length,0);
  assert.equal(requests.length,0);
  dom.window.close();
});

test('event simulation sends only canonical fields and labels prepared stock as unsent',async()=>{
  const {dom,document:d,requests}=await setup({channels:{routes:1,stores:1,bindings:[{id:'real-account',channel:'ml',name:'Real store'}],inbox_counts:{},provider_reads:[],inbox:[],intents:[{created_at:'2026-11-05T15:00:00Z',operation_key:'local',store_name:'Real store',channel:'ml',external_id:'MLB1',sku:'demo.aparelho',quantity:'7',status:'preview',reason:'store_policy_pending'}]}});
  d.querySelector('nav [data-page=channels]').click();
  assert.match(d.querySelector('main').textContent,/Prévia · não enviada/);
  assert.match(d.querySelector('main').textContent,/Envio às contasDesligado/);
  d.querySelector('#event-store').value='real-account';
  d.querySelector('#event-store').dispatchEvent(new dom.window.Event('change',{bubbles:true}));
  d.querySelector('#channel-event-form').dispatchEvent(new dom.window.Event('submit',{bubbles:true,cancelable:true}));
  await new Promise(r=>setImmediate(r));
  const event=requests[0];
  assert.equal(event.store,'real-account');
  assert.equal(event.channel,'ml');
  assert.equal(event.event_type,'order.confirmed');
  assert.deepEqual(Object.keys(event).sort(),['channel','store','event_id','external_id','event_type','depot','order_created_at','occurred_at','items'].sort());
  assert.equal(event.items[0].sku,'demo.aparelho');
  dom.window.close();
});

test('REA equivalence page distinguishes mapped from locally tested behavior',async()=>{
  const parity=JSON.parse(fs.readFileSync(path.join(assets,'../parity.json'),'utf8'));
  const {dom,document:d}=await setup({parity});
  d.querySelector('nav [data-page=parity]').click();
  assert.match(d.querySelector('main').textContent,/Testado localmente/);
  assert.match(d.querySelector('main').textContent,/Parcial/);
  assert.match(d.querySelector('main').textContent,/não foram obtidos/);
  assert.equal(d.querySelectorAll('[data-command],[data-flow-action]').length,0);
  dom.window.close();
});

test('partial receipt submits only positive lines with the receipt identity and lot',async()=>{
  const {dom,document:d,requests}=await setup({purchases:[{id:'purchase1',status:'partial',data:{supplier:'Supplier',depot:'geral',total:'20',stock_posted:false,accounts_posted:false,received:['1','0'],items:[{sku:'demo.aparelho',quantity:'2',unit_price:'10'},{sku:'demo.fone',quantity:'1',unit_price:'0'}]}}]});
  d.querySelector('nav [data-page=purchases]').click();
  const form=d.querySelector('#receipt-form');
  Object.defineProperty(form,'id',{value:form.querySelector('[name=id]')}); // Browser named-control collision
  form.querySelector('[name=receipt_id]').value='R-001';
  form.querySelector('[data-receipt-line="0"] [name=received_quantity]').value='1';
  form.querySelector('[data-receipt-line="0"] [name=lot]').value='L01';
  form.dispatchEvent(new dom.window.Event('submit',{bubbles:true,cancelable:true}));
  await new Promise(r=>setImmediate(r));
  assert.equal(requests[0].kind,'purchase.receive');
  assert.deepEqual(requests[0].payload,{id:'purchase1',receipt_id:'R-001',lines:[{line:0,quantity:'1',lot:'L01'}]});
  dom.window.close();
});

test('financial payment keeps principal, fee and cash account as distinct fields',async()=>{
  const {dom,document:d,requests}=await setup({accounts:[{id:'a1',document_id:'x1',kind:'receivable',amount:'20',status:'partial'}],finance:{banks:[{id:'caixa',name:'Caixa',opening:'0',balance:'0'}],installments:[{id:'i1',account_id:'a1',kind:'receivable',account_status:'partial',amount:'20',paid:'5',remaining:'15',due_date:'2026-11-05'}],payments:[],matches:[]}});
  d.querySelector('nav [data-page=accounts]').click();
  const form=d.querySelector('#payment-form');
  form.querySelector('[name=amount]').value='10';form.querySelector('[name=fee]').value='1';form.querySelector('[name=bank_id]').value='caixa';
  form.dispatchEvent(new dom.window.Event('submit',{bubbles:true,cancelable:true}));
  await new Promise(r=>setImmediate(r));
  assert.equal(requests[0].kind,'finance.pay');
  assert.equal(requests[0].payload.installment_id,'i1');
  assert.equal('id' in requests[0].payload,false);
  assert.equal(requests[0].payload.amount,'10');assert.equal(requests[0].payload.fee,'1');assert.equal(requests[0].payload.bank_id,'caixa');
  dom.window.close();
});

test('manual account keeps issue, competence, recurrence and payment separate',async()=>{
  const {dom,document:d,requests}=await setup();
  dom.window.HTMLElement.prototype.scrollIntoView=()=>{};
  d.querySelector('nav [data-page=accounts]').click();
  d.querySelector('[data-open-form="entry-form"]').click();
  const form=d.querySelector('#entry-form');
  for(const [name,value] of Object.entries({kind:'payable',party:'Fornecedor de teste',amount:'100.01',issued_on:'2026-01-31',competence_on:'2026-01-01',due_date:'2026-01-31',history:'Teste <img src=x>',payment_method:'Transferência',category:'Operação',cc_mala:'100',document_number:'D-1',reference:'LOCAL-EXPENSE-001',occurrence:'installments',count:'3'}))form.querySelector(`[name=${name}]`).value=value;
  form.querySelector('[data-entry-tab=occurrence]').click();
  assert.equal(form.querySelector('[data-entry-pane=payment]').hidden,true);
  assert.equal(form.querySelector('[data-entry-pane=occurrence]').hidden,false);
  form.dispatchEvent(new dom.window.Event('submit',{bubbles:true,cancelable:true}));
  await new Promise(r=>setImmediate(r));
  assert.deepEqual(requests.map(r=>r.kind),['finance.entry.create']);
  assert.equal(requests[0].payload.count,3);
  assert.equal(requests[0].payload.competence_on,'2026-01-01');
  assert.equal(requests[0].payload.occurrence,'installments');
  assert.equal(requests[0].payload.reference,'LOCAL-EXPENSE-001');
  assert.deepEqual(requests[0].payload.cost_centers,{mala:'100'});
  assert.equal(requests[0].payload.rules,'management');
  assert.equal(d.querySelectorAll('main img').length,0);
  dom.window.close();
});

test('contact editing preserves version, roles and literal text without sending messages',async()=>{
  const {dom,document:d,requests}=await setup({contacts:[{id:'C1',code:1,version:3,data:{name:'Teste <img src=x>',person_type:'F',document:'',roles:['customer'],status:'active',country:'Brasil'}}]});
  dom.window.HTMLElement.prototype.scrollIntoView=()=>{};
  d.querySelector('nav [data-page=contacts]').click();
  assert.equal(d.querySelectorAll('main img').length,0);
  d.querySelector('[data-edit-contact="C1"]').click();
  const form=d.querySelector('#contact-form');
  form.querySelector('[name=phone]').value='Telefone de teste';
  form.querySelector('[name=roles][value=supplier]').checked=true;
  form.dispatchEvent(new dom.window.Event('submit',{bubbles:true,cancelable:true}));
  await new Promise(r=>setImmediate(r));
  assert.deepEqual(requests.map(r=>r.kind),['contact.save']);
  assert.equal(requests[0].payload.id,'C1');
  assert.equal(requests[0].payload.version,3);
  assert.deepEqual(requests[0].payload.data.roles,['customer','supplier']);
  assert.equal(requests[0].payload.data.name,'Teste <img src=x>');
  dom.window.close();
});

test('inventory retry after an uncertain response preserves the read identity and never posts balance',async()=>{
  const session={id:'I1',depot:'geral',status:'counting',created_at:'2026-11-05T12:00:00Z',cycle:1,lines:[],reads:[],counted_total:'0'};
  const {dom,document:d}=await setup({inventory:{sessions:[session]}});
  d.querySelector('nav [data-page=inventory]').click();
  const requests=[];
  dom.window.fetch=async(url,options)=>{
    assert.equal(url,'/api/erp-local/commands');
    requests.push(JSON.parse(options.body));
    return {ok:false,status:503,json:async()=>({message:'Resposta incerta de teste'})};
  };
  const form=d.querySelector('#inventory-read');
  form.querySelector('[name=sku]').value='demo.aparelho';
  form.dispatchEvent(new dom.window.Event('submit',{bubbles:true,cancelable:true}));
  await new Promise(r=>setImmediate(r));
  form.dispatchEvent(new dom.window.Event('submit',{bubbles:true,cancelable:true}));
  await new Promise(r=>setImmediate(r));
  assert.equal(requests.length,2);
  assert.equal(requests[0].kind,'inventory.scan');
  assert.equal(requests[0].payload.read_id,requests[1].payload.read_id);
  assert.equal(requests[0].operation_key,requests[1].operation_key);
  assert.equal(d.querySelector('[data-command="inventory.generate"]').disabled,true);
  dom.window.close();
});

test('top menu opens navigation without executing business commands',async()=>{
  const {dom,document:d,requests}=await setup();
  d.querySelector('[data-top-menu=financeiro]').click();
  assert.equal(d.querySelector('#top-menu-financeiro').hidden,false);
  d.querySelector('[data-menu-target=accounts][data-menu-context=receivable]').click();
  assert.match(d.querySelector('header h1').textContent,/Contas a receber/);
  assert.equal(d.querySelector('#top-menu-financeiro').hidden,true);
  assert.equal(requests.length,0);
  d.querySelector('[data-top-menu=estoque]').click();
  assert.equal(d.querySelector('#top-menu-estoque').hidden,false);
  d.dispatchEvent(new dom.window.KeyboardEvent('keydown',{key:'Escape',bubbles:true}));
  assert.equal(d.querySelector('#top-menu-estoque').hidden,true);
  dom.window.close();
});

// M-70 (26/11/2026): o cadastro limpo. Sem a foto, o Formato antigo, Tipo, Preço venda, Unidade e
// Condição; cada caixa do alto com data-campo para o seu pedido. M-109 (27/11): sem a aba Estoque;
// M-111: Estrutura só no produto composto; M-110: das dobras de Características não sobra nenhuma;
// M-112: o alto em Nome | Cor | Formato | Código | Situação, CERTIFICADO + DIMENSÕES e VENDA.
const fullDetails={version:4,unit:'UN',gtin:'7908855913168',gtin_tax:'7908855913175',status:'active',description:'Texto antigo',brand:'Uranyx',location:'A1-03',weight_kg:'0.500',height_cm:'5.000',width_cm:'9.000',length_cm:'17.000',condition:'new',production:'third_party',expiry_date:'2027-01-31',free_shipping:true,net_weight_kg:'0.400',gross_weight_kg:'0.450',volumes:2,items_per_box:'10.000',dimension_unit:'mm',department:'adultoU',dun:[{code:'17891234567892',quantity:'12'}],short_description_html:'<p>Curta</p>',complementary_html:'<p>Texto antigo</p>',external_link:'https://exemplo.com/p',video_url:'https://exemplo.com/v',notes:'Nota',tags:['Azul'],stock_min:'1.000',stock_max:'9.000',crossdocking:3,voltage:'bivolt'};
const fullProduct=(extra={})=>({sku:'dg053.sp',name:'A17 Preto',kind:'simple',components:[],balances:[],price:'199.9000',cost_price:'80.0000',details:{...fullDetails},
 tax:{version:3,data:{origin:'1',ncm:'85171231',cest:'2106400',item_type:'00'}},suppliers:{version:2,rows:[{contact_id:'S1',description:'Fornecedor',code:'F-1',purchase_price:'70',cost_price:'75',warranty_months:12,is_default:true}]},
 images:{version:5,rows:[{id:'img-1',url:'/api/erp-local/catalog/images/img-1',filename:'a.png',width:8,height:6,alt:'Frente'}]},category:{version:1,id:'c1',path:[{name:'Malas'}]},
 structure:{version:0,mode:'physical',components:[],expanded:[]},
 price_table:{line:'dg052,dg053,dg054',line_name:'uranyx A17',department:'Celular',ean:'7908855913175',certificate:'Anatel',certificate_number:'07197-26-18234',model:'A17 Pro Max',warranty_months:12,priority:'sp',photos_url:'https://mega.nz/folder/x',packaging_url:''},...extra});

test('M-70: the product editor shows only the clean head and its tabs, without the old fields',async()=>{
  const {dom,document:d}=await setup({products:[fullProduct()],categories:[{id:'c1',path:'Malas',status:'active'}]});
  dom.window.HTMLElement.prototype.scrollIntoView=()=>{};
  d.querySelector('nav [data-page=products]').click();
  d.querySelector('[data-edit-product]').click();
  const form=d.querySelector('#product-edit-form');
  assert.equal(d.getElementById('title').textContent,'A17 Preto');
  assert.equal(d.body.dataset.productEditor,'true');
  for(const gone of ['[name=unit]','[name=price]','[name=condition]','[name=product_type]','.product-head-image','.product-head-grid','[name=brand]','[name=voltage]','[name=gtin]','[name=department]','[name=dimension_unit]','[name=net_weight_kg]','[name=volumes]','#product-image-gallery','#product-suppliers-body','[name=tax_ncm]','#product-links','[name=stock_min]','[name=stock_max]','[name=crossdocking]','[name=location]'])assert.equal(form.querySelector(gone),null,gone);
  // O "Formato" de hoje é o da M-108 (só informa: Simples/Composto); o antigo (select) não volta.
  assert.doesNotMatch(form.textContent,/Preço venda|Lido da Tabela de Preços/);
  assert.equal(form.querySelector('select[name=format],[name=product_format]'),null);
  // M-358 (03/12/2026): as abas Envio e Especificações (a antiga Características).
  assert.deepEqual([...form.querySelectorAll('[data-product-edit-tab]')].map(b=>b.textContent),['Envio','Especificações']);
  assert.deepEqual([...form.querySelectorAll('[data-product-section]')].map(s=>s.dataset.productSection),['shipping','characteristics']);
  const rows=[...form.querySelectorAll('.product-head-row')];
  // M-211: Composição e Produto modelo entre Nome e Cor; o Modelo (do certificado) depois do Certificado.
  // M-251: o Produto modelo fabricante entre Produto modelo e Cor; "Fotos medidas" saiu da linha do título
  // DIMENSÕES (é a 4ª caixa de Características).
  assert.deepEqual(rows.map(r=>[...r.querySelectorAll('[data-campo]')].map(c=>c.dataset.campo)),[
    ['nome','composicao','produto_modelo','produto_modelo_fabricante','cor','formato','codigo','situacao'],
    // M-358: DIMENSÕES à esquerda do CERTIFICADO; Tag de envio e Prioridade foram para a aba Envio.
    ['comprimento','largura','altura','peso','ean','certificado','modelo','numero','validade','garantia'],
    ['centro_custo','categoria','categoria_venda','condicao','custo','condicao_especial','ncm','duimp_padrao']]);
  assert.equal(form.querySelector('.product-head [data-campo=nome] input[name=name]').value,'A17 Preto');
  assert.match(form.querySelector('[data-campo=codigo]').textContent,/Código \(SKU\)/);assert.equal(form.querySelector('[data-campo=codigo] input').value,'dg053.sp');
  assert.equal(form.querySelector('[data-campo=situacao] [name=status]').checked,true);
  // VENDA: as 4 primeiras são os menus da M-73; depois a Condição (M-122, no lugar da Margem mín), o
  // Custo (R$) da M-109, a Condição de venda (ex-Condição especial, M-123) e a DUIMP.
  // M-125: os obrigatórios com " *".
  assert.deepEqual(['centro_custo','categoria','categoria_venda','tag_envio'].map(campo=>form.querySelector(`[data-campo=${campo}] label`).firstChild.textContent),['Centro de custo *','Categoria *','Categoria de venda *','Tag de envio *']);
  // M-73: o select de Categoria saiu de Características (foi para a linha 2).
  assert.equal(form.querySelector('[name=product_category]'),null);
  // M-276: o NCM (sem asterisco) entre a Condição de venda e a DUIMP padrão.
  assert.deepEqual(['condicao','custo','condicao_especial','ncm','duimp_padrao'].map(campo=>form.querySelector(`[data-campo=${campo}] label`).firstChild.textContent),['Condição','Custo (R$) *','Condição de venda','NCM','DUIMP padrão *']);
  assert.equal(form.querySelector('[data-campo=margem_min]'),null);assert.doesNotMatch(form.textContent,/Margem mín/);
  const characteristics=form.querySelector('[data-product-section=characteristics]');
  assert.equal(characteristics.querySelector('.product-grid'),null);
  assert.equal(characteristics.querySelectorAll('.product-fold').length,0);
  // M-110: sem o painel da direita.
  assert.equal(d.getElementById('action-rail').innerHTML,'');
  fecharCadastro(d);
  const service={...fullProduct({sku:'srv.1',name:'Conserto',kind:'service'})};
  const other=await setup({products:[service]});other.dom.window.HTMLElement.prototype.scrollIntoView=()=>{};
  other.document.querySelector('nav [data-page=products]').click();other.document.querySelector('[data-edit-product]').click();
  assert.deepEqual([...other.document.querySelectorAll('[data-product-edit-tab]')].map(b=>b.textContent),['Envio','Especificações']);
  // O produto composto: + Estrutura (M-111).
  const kit=await setup({products:[fullProduct({sku:'k.1',kind:'kit',structure:{version:1,mode:'virtual',components:[],expanded:[]}})]});kit.dom.window.HTMLElement.prototype.scrollIntoView=()=>{};
  kit.document.querySelector('nav [data-page=products]').click();kit.document.querySelector('[data-edit-product]').click();
  assert.deepEqual([...kit.document.querySelectorAll('[data-product-edit-tab]')].map(b=>b.textContent),['Envio','Especificações','Estrutura']);
});

// M-70: a tela não mostra mais unidade, condição, marca, GTIN, NCM, fornecedores, imagens, preço…
// Salvar parte do produto carregado: o que não está na tela volta exatamente como veio, e Fiscal,
// Fornecedores, Imagens, Tipo e o preço de venda nem vão (o servidor guarda os seus).
test('M-70: saving from the clean screen sends back every hidden field exactly as it was loaded',async()=>{
  const product=fullProduct();
  const {dom,document:d,requests}=await setup({products:[product],categories:[{id:'c1',path:'Malas',status:'active'}]});
  dom.window.HTMLElement.prototype.scrollIntoView=()=>{};
  d.querySelector('nav [data-page=products]').click();
  d.querySelector('[data-edit-product]').click();
  fecharCadastro(d,{mexe:true});
  await ticks();
  assert.deepEqual(requests.map(r=>r.kind),['product.update']);
  const sent=requests[0].payload;
  assert.deepEqual(Object.keys(sent).sort(),['data','sku','version']);
  assert.equal(sent.sku,'dg053.sp');assert.equal(sent.version,4);
  const expected={...fullDetails,name:'A17 Preto 2'};
  // M-109/M-110: o que saiu da tela (Estoque, DUN, complementar, links, observações, tags) não vai:
  // chave ausente = o servidor mantém o guardado. O custo só vai quando mexido no Custo (R$).
  for(const k of ['version','description','weight_kg','stock_min','stock_max','crossdocking','location','dun','complementary_html','external_link','video_url','notes','tags'])delete expected[k];
  assert.deepEqual(sent.data,expected);
  assert.ok(!('price' in sent.data)&&!('description' in sent.data)&&!('weight_kg' in sent.data)&&!('cost_price' in sent.data));
  // Mudanças na tela vão; o resto continua igual ao carregado.
  requests.length=0;d.querySelector('[data-edit-product]').click();
  const again=d.querySelector('#product-edit-form');
  again.querySelector('[name=name]').value='A17 Preto novo';
  const status=again.querySelector('[name=status]');status.checked=false;status.dispatchEvent(new dom.window.Event('change',{bubbles:true}));
  assert.equal(again.querySelector('[data-status-label]').textContent,'Inativo');
  fecharCadastro(d);
  await ticks();
  const changed=requests[0].payload;
  assert.deepEqual(changed.data,{...expected,name:'A17 Preto novo',status:'inactive'});
  // M-73: a categoria troca no menu da linha 2, na hora; o "Salvar produto" nunca a manda.
  assert.equal('category' in changed,false);
  assert.ok(!changed.tax&&!changed.suppliers&&!changed.images&&!changed.type&&!changed.structure);
});

// M-162 (29/11/2026): a aba Anúncios foi refeita (Vincular, Sincronizar, Organizar e as 6 situações
// saíram; os testes dela estão em anuncios.cjs). Aqui fica só que ela lê as linhas do ERP e mostra a
// Situação em texto (Vinculado / Sem vínculo), sem o selo colorido de antes.
test('products list the store listings, orders take IMEIs and payables a cost split',async()=>{
  const rows=[{chave_id:'i1|shopee|L1|',chave:{integration_id:'i1',external_id:'L1',variation_id:null},plataforma:'shopee',plataforma_nome:'Shopee',integration_id:'i1',conta:'Shopee Mega',equipe:'1',anuncio:'L1',variacao:'',nome_anuncio:'Aparelho',sku_anuncio:'demo.aparelho',produto_id:'p1',produto_sku:'demo.aparelho',produto_nome:'Aparelho',produto_situacao:'A',estoque_anuncio:3,estoque_fonte:'enviado',last_sync_status:'ok',last_sync_at:'2026-11-29T12:00:00Z',estoque_produto:8,situacao:'Vinculado',link_id:'k1',origem:'automatico',antes_sku:null,sku_diferente:false,virtual_ligado:false,virtual:null,desfeito_a_mao:false,variacoes_nao_lidas:false,status_loja:'active'},{chave_id:'i2|shopee|L2|',chave:{integration_id:'i2',external_id:'L2',variation_id:null},plataforma:'shopee',plataforma_nome:'Shopee',integration_id:'i2',conta:'Banida',equipe:null,anuncio:'L2',variacao:'',nome_anuncio:'Velho',sku_anuncio:'velho',produto_id:null,produto_sku:null,produto_nome:null,produto_situacao:null,estoque_anuncio:0,estoque_fonte:'lido',last_sync_status:null,last_sync_at:null,estoque_produto:null,situacao:'Sem vínculo',link_id:null,origem:null,antes_sku:null,sku_diferente:false,virtual_ligado:false,virtual:null,desfeito_a_mao:false,variacoes_nao_lidas:false,status_loja:'active'}];
  const order={id:'O1',status:'reserved',data:{external_id:'900151',channel:'local',store:'manual',depot:'geral',total:'10.00',created_at:'2026-11-17T12:00:00Z',items:[{sku:'demo.aparelho',quantity:'2',unit_price:'10.00'}],requirements:{'demo.aparelho':'2'}}};
  const {dom,document:d,requests}=await setup({rows,counts:{linked:1,archived:1,hidden:0},total:2,orders:[order],order_imeis:{O1:{'demo.aparelho':[['490154203237518']]}}});
  dom.window.HTMLElement.prototype.scrollIntoView=()=>{};
  d.querySelector('nav [data-page=products]').click();
  d.querySelector('[data-products-view=listings]').click();
  await new Promise(r=>setImmediate(r));await new Promise(r=>setImmediate(r));
  const situacoes=[...d.querySelectorAll('table.lst-grid tbody tr')].map(tr=>tr.lastElementChild.textContent);
  assert.deepEqual(situacoes,['Vinculado','Sem vínculo']);
  assert.equal(d.querySelectorAll('table.lst-grid .badge').length,0,'Situação em texto simples, sem cor');
  for(const name of ['data-listings-refresh','data-listings-link','data-listings-organize'])assert.equal(d.querySelector(`[${name}]`),null);
  d.querySelector('nav [data-page=orders]').click();
  d.querySelector('[data-edit-sale="O1"]')?.click();
  const first=d.querySelector('[data-imei="demo.aparelho"][data-unit="0"][data-slot="0"]');
  assert.ok(first,'quadro de IMEI no pedido');
  assert.equal(first.value,'490154203237518');
  d.querySelector('[data-imei="demo.aparelho"][data-unit="1"][data-slot="0"]').value='356938035643809';
  d.querySelector('[data-imei-save="demo.aparelho"]').click();
  await new Promise(r=>setImmediate(r));
  const sent=requests.find(r=>r.kind==='order.imei.save');
  assert.deepEqual(sent.payload,{id:'O1',sku:'demo.aparelho',units:[['490154203237518'],['356938035643809']]});
});

// M-71 (26/11/2026): EAN, Modelo, Certificado, Número e Validade no alto, só para leitura, lidos da
// Tabela de Preços (price_table.for_sku). Sem dado = caixa vazia, sem "SEM GTIN"; a cópia antiga
// (sem a Validade e sem pricing_id) não quebra a tela; nada disso vai na gravação.
test('M-71: the first row reads EAN, model and certificate from the Tabela de Preços and never writes them',async()=>{
  const open=async product=>{
    const ctx=await setup({products:[product],categories:[{id:'c1',path:'Malas',status:'active'}]});
    ctx.dom.window.HTMLElement.prototype.scrollIntoView=()=>{};
    ctx.document.querySelector('nav [data-page=products]').click();ctx.document.querySelector('[data-edit-product]').click();
    await ticks();
    return ctx;
  };
  // M-112: os cinco ficam no grupo CERTIFICADO (linha 2); a linha 1 é Nome | Cor | Formato | Código | Situação.
  // M-142: o Certificado é uma caixa de menu (mostra só o tipo); sem resposta do DaVinci (aqui, 503), as
  // caixas mostram a cópia da Tabela de Preços do ERP, travadas.
  const row=d=>[...d.querySelectorAll('.product-group[data-grupo=certificado] [data-campo]')];
  const values=d=>row(d).map(c=>c.querySelector('input')?c.querySelector('input').value:c.querySelector('[data-p2-menu]').textContent);
  const fresh=fullProduct();fresh.price_table={...fresh.price_table,certificate_valid_until:'20/02/2028',pricing_id:'7b0c2c1e-8f0e-4c55-9a51-2f0b8a3c1d10'};
  const {dom,document:d,requests}=await open(fresh);
  // M-125: Modelo obrigatório (" *"); o EAN não. M-142: Certificado, Número e Validade deixaram de ser.
  // M-187: + Garantia (meses) depois de Validade (a da cópia do ERP, sem resposta do DaVinci).
  // M-211: "Modelo do certificado *" depois do Certificado; Composição e Produto modelo na linha 1.
  assert.deepEqual(row(d).map(c=>c.querySelector('label').firstChild.textContent),['EAN','Certificado','Modelo do certificado *','Número','Validade','Garantia (meses)']);
  // M-251: + "Produto modelo fabricante" (sem asterisco) entre Produto modelo e Cor.
  assert.deepEqual([...d.querySelectorAll('.product-group[data-grupo=descricao] [data-campo]')].map(c=>c.querySelector('label').firstChild.textContent),['Nome *','Composição','Produto modelo','Produto modelo fabricante','Cor','Formato','Código (SKU)','Situação']);
  assert.deepEqual(values(d),['7908855913175','Anatel','A17 Pro Max','07197-26-18234','20/02/2028','12']);
  for(const input of row(d).map(c=>c.querySelector('input')).filter(Boolean)){assert.equal(input.disabled,true);assert.equal(input.name,'');assert.equal(input.placeholder,'');}
  assert.equal(d.querySelector('[data-campo=certificado] [data-p2-menu]').disabled,true);assert.equal(d.querySelector('[data-campo=certificado] [data-p2-menu]').name,'');
  // O EAN da Tabela de Preços é outro campo: o GTIN do cadastro (o da nota) aparece na dica.
  assert.match(d.querySelector('[data-campo=ean] input').title,/GTIN do cadastro, que vai na nota, é 7908855913168/);
  fecharCadastro(d,{mexe:true});
  await ticks();
  const data=requests[0].payload.data;
  assert.equal(data.gtin,'7908855913168');
  for(const k of ['ean','model','certificate','certificate_number','certificate_valid_until','pricing_id'])assert.equal(k in data,false,k);
  // Cópia antiga da Tabela de Preços: sem Validade, a caixa fica vazia.
  const old=await open(fullProduct());
  assert.deepEqual(values(old.document),['7908855913175','Anatel','A17 Pro Max','07197-26-18234','','12']);
  // Sem linha na Tabela de Preços (ou sem certificado): tudo vazio, sem "SEM GTIN".
  const none=await open(fullProduct({price_table:null}));
  assert.deepEqual(values(none.document),['','—','','','','']);
  assert.doesNotMatch(none.document.querySelector('.product-head').innerHTML,/SEM GTIN/);
});

// M-72 (26/11/2026): Comprimento, Largura, Altura e Peso na linha 3 (os campos de sempre, em cm);
// mexido vai, não mexido volta como veio.
test('M-72: the third row edits the stored measures in cm and keeps the untouched ones as loaded',async()=>{
  const {dom,document:d,requests}=await setup({products:[fullProduct()],categories:[{id:'c1',path:'Malas',status:'active'}]});
  dom.window.HTMLElement.prototype.scrollIntoView=()=>{};
  d.querySelector('nav [data-page=products]').click();d.querySelector('[data-edit-product]').click();
  // M-112: as quatro medidas no grupo DIMENSÕES; Fotos e Embalagem foram para MARKETING (Características).
  // M-124: a caixa Real (a primeira) é o campo de sempre; M-125: " *" no rótulo da medida.
  const cells=[...d.querySelectorAll('.product-group[data-grupo=dimensoes] .product-group-cells>[data-campo]')];
  assert.deepEqual(cells.map(c=>[c.querySelector('label').firstChild.textContent,c.querySelector('input').name,c.querySelector('input').value]),
    [['Comprimento (cm) *','length_cm','17'],['Largura (cm) *','width_cm','9'],['Altura (cm) *','height_cm','5'],['Peso (kg) *','gross_weight_kg','0.45']]);
  // M-126: o terceiro quadro, Fotos salvado, logo depois de Embalagem. M-251: Fotos medidas, o quarto.
  assert.deepEqual([...d.querySelectorAll('[data-product-section=characteristics] .product-group[data-grupo=marketing] [data-campo]')].map(c=>c.dataset.campo),['fotos','embalagem','fotos_salvado','fotos_medidas']);
  assert.equal(d.querySelector('.product-head [data-campo=fotos],.product-head [data-campo=embalagem],[data-campo=vazio]'),null);
  assert.equal(d.querySelector('[name=net_weight_kg]'),null);
  const form=d.querySelector('#product-edit-form');
  form.querySelector('[name=length_cm]').value='18.5';form.querySelector('[name=gross_weight_kg]').value='';
  fecharCadastro(d);
  await ticks();
  const data=requests[0].payload.data;
  assert.equal(data.length_cm,'18.5');assert.equal(data.gross_weight_kg,null);
  assert.equal(data.width_cm,'9.000');assert.equal(data.height_cm,'5.000');assert.equal(data.net_weight_kg,'0.400');assert.equal(data.dimension_unit,'mm');
  // Modo Consulta: os campos ficam travados como o resto do cadastro.
  const ro=await setup({products:[fullProduct()],consulta:{active:true}});ro.dom.window.HTMLElement.prototype.scrollIntoView=()=>{};
  ro.document.querySelector('nav [data-page=products]').click();ro.document.querySelector('[data-edit-product]').click();
  assert.ok(ro.document.querySelector('#product-edit-form.read-only [name=length_cm]'));
});

// M-72: Fotos e Embalagem com o selo da Tabela de Preços › Produtos, lido da API do DaVinci pela linha
// (pricing_id). Dentro da moldura, clicar pede à moldura a mesma janela; o que ela devolve troca o selo.
const LINHA_ID='7b0c2c1e-8f0e-4c55-9a51-2f0b8a3c1d10';
const comLinha=(extra={})=>{const p=fullProduct();p.price_table={...p.price_table,pricing_id:LINHA_ID,certificate_valid_until:'20/02/2028',...extra};return p;};
async function mediaEditor(product,{media,status=200,embedded=true,consulta}={}){
  const ctx=await setup({products:[product],...(consulta?{consulta}:{})});
  const w=ctx.dom.window,posted=[],asked=[];w.HTMLElement.prototype.scrollIntoView=()=>{};
  const parent={postMessage:(m,origin)=>posted.push([m,origin])};
  if(embedded){Object.defineProperty(w,'parent',{configurable:true,get:()=>parent});w.document.body.classList.add('embedded');}
  const plain=w.fetch;
  w.fetch=async(url,options)=>{if(String(url).startsWith('/api/pricing/mega/products/')){asked.push([url,options?.credentials]);return {ok:status<400,status,json:async()=>media};}return plain(url,options);};
  ctx.document.querySelector('nav [data-page=products]').click();ctx.document.querySelector('[data-edit-product]').click();
  for(let i=0;i<4;i++)await new Promise(r=>setImmediate(r));
  const from=(data,source=parent,origin='http://127.0.0.1:8765')=>{const ev=new w.Event('message');Object.defineProperties(ev,{data:{value:data},source:{value:source},origin:{value:origin}});w.dispatchEvent(ev);};
  const selo=campo=>ctx.document.querySelector(`[data-campo=${campo}] .p2-midia, [data-campo=${campo}] .p2-midia-none`);
  return {...ctx,posted,asked,parent,from,selo};
}
const mediaRow={id:LINHA_ID,sku:'dg052,dg053,dg054',name:'uranyx A17',department:'celular',fotos_url:'https://mega.nz/folder/x',fotos_path:'/Celular/A17',embalagens_url:null,embalagens_path:null,fotos_count:3,videos_count:1,embalagens_count:null,midias_contadas_em:null,irmaos:[],pode_editar:true};

test('M-72: Fotos and Embalagem show the Tabela de Preços selos and open the same window through the frame',async()=>{
  const e=await mediaEditor(comLinha(),{media:{...mediaRow}});
  assert.deepEqual(e.asked,[[`/api/pricing/mega/products/${LINHA_ID}`,'same-origin']]);
  const fotos=e.selo('fotos'),embalagem=e.selo('embalagem');
  assert.equal(fotos.tagName,'BUTTON');assert.equal(fotos.type,'button');assert.ok(fotos.classList.contains('is-ok'));
  assert.equal(fotos.textContent,'3 fotos1 vídeo');assert.equal(fotos.title,'Pasta no MEGA: /Celular/A17');
  assert.equal(embalagem.tagName,'BUTTON');assert.ok(embalagem.classList.contains('is-vazio'));assert.equal(embalagem.textContent,'+ Adicionar');
  assert.equal(e.document.querySelector('[data-campo=fotos] label').firstChild.textContent,'Fotos');
  assert.equal(e.document.querySelector('[data-campo=embalagem] label').firstChild.textContent,'Embalagem');
  embalagem.click();fotos.click();
  assert.deepEqual(JSON.parse(JSON.stringify(e.posted)),[[{tipo:'erp-abrir-midias',pricing_id:LINHA_ID,aba:'embalagens'},'http://127.0.0.1:8765'],[{tipo:'erp-abrir-midias',pricing_id:LINHA_ID,aba:'fotos'},'http://127.0.0.1:8765']]);
  assert.equal(e.requests.length,0,'abrir a janela não salva o produto');
  // A moldura devolve o que mudou: só dela (mesmo site e o próprio parent) é aceito.
  e.from({tipo:'erp-midias',pricing_id:LINHA_ID,campos:{embalagens_path:'/Celular/A17/Embalagens',embalagens_count:2}},{postMessage(){}});
  e.from({tipo:'erp-midias',pricing_id:LINHA_ID,campos:{embalagens_path:'/x',embalagens_count:9}},e.parent,'https://outro.test');
  assert.equal(e.selo('embalagem').textContent,'+ Adicionar');
  e.from({tipo:'erp-midias-enviando',pricing_id:LINHA_ID,ativo:true});
  assert.equal(e.selo('fotos').textContent,'Enviando…');
  e.from({tipo:'erp-midias',pricing_id:LINHA_ID,campos:{embalagens_path:'/Celular/A17/Embalagens',embalagens_count:2,fotos_count:4}});
  e.from({tipo:'erp-midias-enviando',pricing_id:LINHA_ID,ativo:false});
  assert.equal(e.selo('embalagem').textContent,'2 arquivos');assert.equal(e.selo('fotos').textContent,'4 fotos1 vídeo');
  // Funciona no modo Consulta (é a API do DaVinci, não a trava do ERP).
  const consulta=await mediaEditor(comLinha(),{media:{...mediaRow},consulta:{active:true}});
  consulta.selo('fotos').click();assert.equal(consulta.posted.length,1);
});

test('M-72: without a line, without permission, outside the frame or without the DaVinci the selos only read',async()=>{
  // Sem linha na Tabela de Preços: os dois apagados, com a dica.
  const none=await mediaEditor(fullProduct({price_table:null}),{media:mediaRow});
  for(const campo of ['fotos','embalagem']){const b=none.selo(campo);assert.equal(b.disabled,true);assert.equal(b.title,'Produto sem linha na Tabela de Preços');assert.equal(b.textContent,'+ Adicionar');}
  assert.deepEqual(none.asked,[]);
  // Quem não pode editar e não há pasta: "—", como na Tabela de Preços.
  const viewer=await mediaEditor(comLinha(),{media:{...mediaRow,fotos_url:null,fotos_path:null,fotos_count:null,videos_count:null,pode_editar:false}});
  assert.equal(viewer.selo('fotos').textContent,'—');assert.equal(viewer.selo('embalagem').textContent,'—');
  // Fora da moldura (o ERP aberto sozinho): o selo vira link que abre a pasta.
  const alone=await mediaEditor(comLinha(),{media:{...mediaRow},embedded:false});
  const link=alone.selo('fotos');assert.equal(link.tagName,'A');assert.equal(link.getAttribute('href'),'https://mega.nz/folder/x');assert.equal(link.target,'_blank');assert.match(link.rel,/noopener/);assert.equal(link.textContent,'3 fotos1 vídeo');
  assert.equal(alone.selo('embalagem').textContent,'—');
  link.click();assert.equal(alone.posted.length,0);
  // DaVinci sem resposta, ou a cópia antiga sem pricing_id: links da cópia da Tabela de Preços.
  for(const e of [await mediaEditor(comLinha(),{media:{},status:502}),await mediaEditor(fullProduct(),{media:mediaRow})]){
    const f=e.selo('fotos');assert.equal(f.tagName,'A');assert.equal(f.textContent,'Ver pasta');assert.equal(f.getAttribute('href'),'https://mega.nz/folder/x');
    assert.equal(e.selo('embalagem').textContent,'—');
  }
  // Link que não é https não vira link.
  const bad=await mediaEditor(comLinha({pricing_id:undefined,photos_url:'javascript:alert(1)'}),{media:mediaRow});
  assert.equal(bad.selo('fotos').textContent,'—');
});

// M-74 (26/11/2026): Condição especial e DUIMP padrão do PRODUTO, lidos e gravados na API do DaVinci
// (/api/produto-regras) com o login da pessoa. Em branco = o herdado da categoria de venda em cinza.
// Nada disso vai no "Salvar produto". M-122 (28/11/2026): a Margem mín (%) saiu da tela (o DaVinci
// continua com ela; a tela não mostra nem manda margem_min). M-123: "Condição especial" → "Condição de venda".
const regrasVazias={sku:'dg053.sp',sku_base:'dg053',margem_min:null,margem_min_herdada:0.18,margem_min_origem:'da categoria de venda Regular (Celular)',duimp_padrao:null,duimp_herdada:'celular importado pela duimp 26BR0003333333-3',duimp_importacao:null,condicoes:[],condicao_resumo:'—',condicao_ids:[],condicao_nomes:[],pode_editar:true};
const ticks=async(n=6)=>{for(let i=0;i<n;i++)await new Promise(r=>setImmediate(r));};
// M-142/M-143 (28/11/2026): o que o GET /api/produto-regras traz a mais desde estes pedidos, como o
// servidor (routers/produto_regras._saida), para os testes que não dizem: Modelo digitado (modelo) e o
// que vale (modelo_efetivo/origem/travado), o bloco certificado (sem certificado, pela família do código)
// e o bloco categoria_venda — com linha, a da linha (caso "linha"; centro escolhido de outro
// departamento = "linha_outro_centro", travada); sem linha, a guardada no produto (categoria_venda_id)
// pelas tabelas de contas de mentira abaixo (o centro que vale = o escolhido ou o herdado).
const tabelasM143={CEL:{tabela:'Contas Celular',opcoes:[['CV-CEL-ACE','Acessórios',1],['CV-CEL-REG','Regular',3],['CV-CEL-ROB','Robusto',4]]},MAL:{tabela:'Contas Mala',opcoes:[['CV-MAL-DES','mala despacho',4],['CV-MAL-BOR','mala bordo',3],['CV-MAL-ACE','Acessórios',1],['CV-MAL-FRA','frasqueira',2]]},ELE:{tabela:'Contas Eletro',opcoes:[['CV-ELE-ACE','Acessórios',1],['CV-ELE-AIR','Airfryer',2]]}};
const nomesCentroM143={CEL:'Celular',ELE:'Eletro',MAL:'Mala',BRI:'Brinquedos',PAP:'Papelaria'};
const azM143=lista=>[...lista].sort((a,b)=>a.nome.localeCompare(b.nome,'pt-BR',{sensitivity:'base'}));
const categoriaM143=id=>{for(const [centro,t] of Object.entries(tabelasM143)){const o=t.opcoes.find(o=>o[0]===id);if(o)return {segment_id:o[0],nome:o[1],product_type:o[2],centro,tabela:t.tabela};}return null;};
const familiaM142=sku=>String(sku||'').trim().toLowerCase().split('+')[0].split('.')[0];
function categoriaVendaComoServidor(d){
  const linha=d.linha;
  if(linha){
    const nome=linha.centro_custo||linha.departamento,tem=!!linha.categoria_venda;
    const base={segment_id:tem?linha.segment_id:null,nome:tem?linha.categoria_venda:null,ativa:tem?linha.categoria_venda_ativa!==false:null,product_type:tem?linha.product_type:null,origem:tem?'linha':null,centro_custo:nome,tabela:`Contas ${nome}`,guardada_outra_tabela:null};
    if(d.centro_custo_id&&d.centro_custo_id!==linha.centro_custo_id)return {...base,caso:'linha_outro_centro',editavel:false,opcoes:[],nota:`A linha da Tabela de Preços é do ${linha.departamento}: a categoria de venda é a da linha. Para mudar, volte o centro de custo para ${nome}.`};
    return {...base,caso:'linha',editavel:true,opcoes:azM143(linha.opcoes||[]).map(o=>({segment_id:o.segment_id,nome:o.nome,product_type:o.product_type})),nota:`Categorias de Contas ${nome}. Vale para a linha inteira da Tabela de Preços e muda o preço (pede confirmação).`};
  }
  const id=d.centro_custo_id||d.centro_custo_herdado?.id||null,centro=id?nomesCentroM143[id]||id:null;
  const vazio={segment_id:null,nome:null,ativa:null,product_type:null,origem:null,centro_custo:centro,tabela:null,opcoes:[],guardada_outra_tabela:null,editavel:false};
  if(!centro)return {...vazio,caso:'sem_centro',nota:'Escolha primeiro o centro de custo.'};
  const t=tabelasM143[id];
  if(!t)return {...vazio,caso:'sem_tabela',nota:`O centro de custo ${centro} não tem tabela de contas: sem categorias de venda para escolher.`};
  const g=d.categoria_venda_id?categoriaM143(d.categoria_venda_id):null,ok=!!g&&g.centro===id;
  return {caso:'produto',editavel:true,segment_id:ok?g.segment_id:null,nome:ok?g.nome:null,ativa:ok?true:null,product_type:ok?g.product_type:null,origem:ok?'produto':null,centro_custo:centro,tabela:t.tabela,
    opcoes:azM143(t.opcoes.map(([segment_id,nome,product_type])=>({segment_id,nome,product_type}))),nota:`Categorias de ${t.tabela} (pelo centro de custo ${centro}).`,guardada_outra_tabela:g&&!ok?{segment_id:g.segment_id,nome:g.nome,tabela:g.tabela}:null};
}
function comoServidorM142(data){
  const d=JSON.parse(JSON.stringify(data)),f=familiaM142(d.sku),kit=String(d.sku||'').includes('+');
  if(!('modelo' in d))d.modelo=null;
  if(!('certificado' in d))d.certificado={familia:f,origem:null,id:null,rotulo:null,tipo:null,numero:null,validade:null,fim:null,modelo:null,produto:null,garantia_meses:null,kit,dica_kit:kit?`herdado do ${f}; mude no produto`:null,nota:`Escolha uma das certificações de Importação › Certificações. Vale para todos os produtos cujo código começa por ${f} (todas as tags e os kits).`};
  // M-210 item 5 (01/12/2026): o "Modelo do certificado" — sem certificado, vazio (o digitado continua
  // guardado em `modelo`); com certificado, como antes.
  if(!('modelo_efetivo' in d)){const com=!!d.certificado?.id;Object.assign(d,{modelo_efetivo:com?d.modelo:null,modelo_origem:com&&d.modelo?'digitado':null,modelo_travado:false});}
  // M-210: a Composição e o Produto modelo (os testes que não dizem: nenhum).
  for(const k of ['composicao_id','composicao','composicao_estrutura','composicao_origem','composicao_centro_custo_id','composicao_centro_custo','composicao_tag','produto_modelo_id','produto_modelo','produto_modelo_centro_custo_id','produto_modelo_centro_custo'])if(!(k in d))d[k]=null;
  if(!('categoria_venda' in d))d.categoria_venda=categoriaVendaComoServidor(d);
  if(!('avisos' in d))d.avisos=[];
  // M-186/M-187: o EAN (sem linha com EAN aqui: o que vale é o digitado) e a origem da garantia.
  if(!('ean_efetivo' in d))Object.assign(d,{ean:d.ean??null,ean_efetivo:d.ean??null,ean_origem:d.ean?'digitado':null});
  if(!('ean_aviso' in d))d.ean_aviso=null;
  if(!('garantia_origem' in d))d.garantia_origem=d.linha?'linha':null;
  if(!('garantia_certificado' in d))d.garantia_certificado=null;
  return d;
}
// M-143 item 5, como o servidor: no produto SEM linha, o centro que vale mudou e a guardada não é da
// tabela do centro novo → ela sai e o PUT devolve o aviso.
function centroComoServidorM143(data,novoId){
  if(data.linha||!data.categoria_venda_id)return [];
  const antes=data.centro_custo_id||data.centro_custo_herdado?.id||null,depois=novoId||data.centro_custo_herdado?.id||null;
  const g=categoriaM143(data.categoria_venda_id);
  if(antes===depois||!g||g.centro===depois)return [];
  data.categoria_venda_id=null;
  return [`A categoria de venda "${g.nome}" era de ${g.tabela} e foi apagada. Escolha a nova.`];
}
async function rulesEditor(product,{rules=regrasVazias,status=200,consulta}={}){
  const ctx=await setup({products:[product],...(consulta?{consulta}:{})});
  const w=ctx.dom.window,calls=[];w.HTMLElement.prototype.scrollIntoView=()=>{};
  const data=JSON.parse(JSON.stringify(rules)),copia=()=>comoServidorM142(data);
  const plain=w.fetch;
  w.fetch=async(url,options={})=>{
    url=String(url);
    if(!url.startsWith('/api/produto-regras/'))return plain(url,options);
    // A chamada da LISTA (M-114…M-116, todos os produtos de uma vez) tem os testes dela; aqui, só o cadastro.
    if(url==='/api/produto-regras/lista')return {ok:false,status:404,json:async()=>({})};
    const method=options.method||'GET',body=options.body?JSON.parse(options.body):undefined;
    calls.push({url,method,body,credentials:options.credentials});
    if(status>=400)return {ok:false,status,json:async()=>({})};
    if(method==='PUT'){
      if(body.duimp_padrao==='recusada')return {ok:false,status:400,json:async()=>({detail:{code:'duimp_invalida',message:'Recusado pelo DaVinci.'}})};
      for(const [k,v] of Object.entries(body))data[k]=k==='margem_min'&&v!==null?Number(v):v;
    }
    if(method==='POST'){data.condicoes.push({id:'c'+(data.condicoes.length+1),pedido_de:body.pedido_de,pedido_ate:body.pedido_ate,piso:body.piso,vigente:true});data.condicao_resumo='até 30/11 · piso 5%';return {ok:true,status:201,json:async()=>copia()};}
    if(method==='DELETE'){data.condicoes=data.condicoes.filter(c=>!url.split('?')[0].endsWith('/condicoes/'+c.id));if(!data.condicoes.length)data.condicao_resumo='—';return {ok:true,status:204,json:async()=>{throw new Error('sem corpo');}};}
    return {ok:true,status:200,json:async()=>copia()};
  };
  ctx.document.querySelector('nav [data-page=products]').click();ctx.document.querySelector('[data-edit-product]').click();
  await ticks();
  const cell=campo=>ctx.document.querySelector(`[data-campo=${campo}]`);
  const input=campo=>cell(campo).querySelector('input');
  const change=(el,value)=>{el.value=value;el.dispatchEvent(new w.Event('change',{bubbles:true}));};
  return {...ctx,w,calls,data,cell,input,change,notice:()=>ctx.document.getElementById('notice').textContent};
}

test('M-74/M-122/M-123: VENDA shows Condição de venda and DUIMP padrão from the DaVinci, the inherited value in grey; the Margem mín (%) left the screen',async()=>{
  const e=await rulesEditor(fullProduct());
  // M-73: o endereço leva a categoria do produto (e a linha, quando o ERP a tem).
  assert.deepEqual(e.calls,[{url:'/api/produto-regras/dg053.sp?categoria=Malas',method:'GET',body:undefined,credentials:'same-origin'}]);
  // M-122: no grupo VENDA, a Condição no lugar da Margem mín; depois o Custo (R$) da M-109.
  const row=[...e.document.querySelectorAll('.product-group[data-grupo=venda] [data-campo]')];
  // M-276: + NCM entre a Condição de venda e a DUIMP padrão. M-358: sem a Tag de envio e a Prioridade (aba Envio).
  assert.deepEqual(row.map(c=>c.dataset.campo),['centro_custo','categoria','categoria_venda','condicao','custo','condicao_especial','ncm','duimp_padrao']);
  assert.deepEqual(row.slice(0,3).map(c=>c.querySelector('label').firstChild.textContent),['Centro de custo *','Categoria *','Categoria de venda *']);
  assert.deepEqual([3,5,6,7].map(i=>row[i].querySelector('label').firstChild.textContent),['Condição','Condição de venda','NCM','DUIMP padrão *']);
  assert.equal(e.cell('margem_min'),null);assert.equal(e.document.querySelector('[data-p2-regra=margem_min]'),null);
  assert.doesNotMatch(e.document.querySelector('#product-edit-form').textContent,/Margem mín|Condição especial/);
  const duimp=e.input('duimp_padrao'),botao=e.cell('condicao_especial').querySelector('button');
  // Em branco: o herdado aparece em cinza (placeholder), nunca como valor.
  assert.equal(duimp.value,'');assert.equal(duimp.placeholder,'celular importado pela duimp 26BR0003333333-3');assert.equal(duimp.maxLength,75);assert.equal(duimp.disabled,false);
  assert.match(duimp.title,/código dg053 em todas as tags/);
  assert.equal(botao.textContent,'—');assert.ok(botao.classList.contains('is-vazio'));assert.equal(botao.type,'button');
  assert.match(botao.title,/Clique para ver, incluir ou remover a condição de venda deste produto\./);
  // Sem name: o "Salvar produto" nunca manda esses campos.
  assert.equal(duimp.name,'');
  // Com valor do produto: o valor aparece; o herdado continua na dica. A margem própria (12,5%) continua
  // guardada no DaVinci, mas não aparece no cadastro.
  const cheio=await rulesEditor(fullProduct(),{rules:{...regrasVazias,margem_min:0.125,duimp_padrao:'dg053 pela duimp P',duimp_importacao:'produto importado pela duimp 26BR0001398015-8',condicao_resumo:'até 30/11 · piso 5%'}});
  assert.equal(cheio.input('duimp_padrao').value,'dg053 pela duimp P');
  assert.match(cheio.input('duimp_padrao').title,/DUIMP na Importação, que vai na nota no lugar desta: produto importado/);
  assert.equal(cheio.cell('condicao_especial').querySelector('button').textContent,'até 30/11 · piso 5%');
  assert.equal(cheio.cell('margem_min'),null);assert.doesNotMatch(cheio.document.querySelector('.product-head').textContent,/12,5/);
  assert.ok(![...cheio.document.querySelectorAll('.product-head input')].some(i=>i.value==='12,5'));
});

test('M-74/M-122: typing the DUIMP saves through the DaVinci API, blank goes back to inherit; margem_min is never sent and Salvar produto never sends them',async()=>{
  const e=await rulesEditor(fullProduct({}),{rules:{...regrasVazias,margem_min:0.2}});
  // DUIMP: "|" não vai; texto vai; vazio volta a herdar; o DaVinci recusando, o campo volta ao gravado.
  e.change(e.input('duimp_padrao'),'duimp 1 | duimp 2');await ticks();
  assert.equal(e.calls.length,1);assert.match(e.notice(),/não pode ter "\|"/);
  e.change(e.input('duimp_padrao'),'  dg053 pela duimp P  ');await ticks();
  assert.deepEqual(e.calls.at(-1),{url:'/api/produto-regras/dg053.sp?categoria=Malas',method:'PUT',body:{duimp_padrao:'dg053 pela duimp P'},credentials:'same-origin'});
  assert.equal(e.input('duimp_padrao').value,'dg053 pela duimp P');assert.match(e.notice(),/DUIMP padrão de dg053 gravada/);
  e.change(e.input('duimp_padrao'),'recusada');await ticks();
  assert.match(e.notice(),/Recusado pelo DaVinci/);assert.equal(e.input('duimp_padrao').value,'dg053 pela duimp P');
  e.change(e.input('duimp_padrao'),'');await ticks();
  assert.deepEqual(e.calls.at(-1).body,{duimp_padrao:null});assert.equal(e.input('duimp_padrao').value,'');assert.match(e.notice(),/volta a usar a da categoria de venda/);
  // Escape volta ao gravado sem mandar nada.
  const antes=e.calls.length;e.input('duimp_padrao').value='digitado';
  e.input('duimp_padrao').dispatchEvent(new e.w.KeyboardEvent('keydown',{key:'Escape',bubbles:true,cancelable:true}));
  assert.equal(e.input('duimp_padrao').value,'');assert.equal(e.calls.length,antes);
  // A margem mín não vai em nenhuma chamada (sem a chave, o DaVinci mantém os 20%).
  assert.ok(e.calls.every(c=>!c.body||!('margem_min' in c.body)));assert.equal(e.data.margem_min,0.2);
  // Enter grava o campo e não envia o formulário do produto.
  const enter=new e.w.KeyboardEvent('keydown',{key:'Enter',bubbles:true,cancelable:true});
  e.input('duimp_padrao').dispatchEvent(enter);assert.equal(enter.defaultPrevented,true);
  await ticks();assert.equal(e.requests.length,0);
  // O "Salvar produto" não leva Margem mín, DUIMP, Condição nem Condição de venda.
  fecharCadastro(e.document,{mexe:true});await ticks();
  assert.deepEqual(e.requests.map(r=>r.kind),['product.update']);
  for(const k of ['margem_min','duimp_padrao','condicao','condicao_ids','condicao_especial','p2_condicao_de'])assert.equal(k in e.requests[0].payload.data,false,k);
  // O condition do Bling (novo/usado) volta como foi carregado: a Condição da M-122 não é ele.
  assert.equal(e.requests[0].payload.data.condition,'new');
});

test('M-74: works in modo Consulta, the non-admin sees them locked and without the DaVinci they stay empty',async()=>{
  // Modo Consulta: o cadastro trava, estes não (são do DaVinci, não do ERP).
  const c=await rulesEditor(fullProduct(),{consulta:{active:true}});
  assert.ok(c.document.querySelector('#product-edit-form.read-only'));
  assert.equal(c.input('duimp_padrao').disabled,false);assert.equal(c.cell('condicao_especial').querySelector('button').disabled,false);
  c.change(c.input('duimp_padrao'),'duimp da consulta');await ticks();
  assert.deepEqual(c.calls.at(-1).body,{duimp_padrao:'duimp da consulta'});assert.equal(c.requests.length,0);
  // Quem não é administrador vê travado (e vê as condições, sem incluir nem remover).
  const v=await rulesEditor(fullProduct(),{rules:{...regrasVazias,pode_editar:false,condicoes:[{id:'c1',pedido_de:'2026-11-20',pedido_ate:'2026-11-30',piso:'0.0500',vigente:true}],condicao_resumo:'até 30/11 · piso 5%'}});
  assert.equal(v.input('duimp_padrao').disabled,true);
  assert.match(v.input('duimp_padrao').title,/Só o administrador altera/);
  v.change(v.input('duimp_padrao'),'3');await ticks();assert.equal(v.calls.length,1);
  assert.match(v.cell('condicao_especial').querySelector('button').title,/Clique para ver a condição de venda deste produto/);
  v.cell('condicao_especial').querySelector('button').click();
  const janela=v.document.getElementById('p2-condicao-dialog');
  assert.ok(janela);assert.equal(janela.querySelector('[data-p2-condicao-add]'),null);assert.equal(janela.querySelector('[data-p2-condicao-del]'),null);
  assert.match(janela.textContent,/20\/11\/2026 até 30\/11\/2026 · margem mínima 5%/);
  // DaVinci sem resposta: campos vazios e travados, com a dica.
  const off=await rulesEditor(fullProduct(),{status:502});
  assert.equal(off.input('duimp_padrao').disabled,true);assert.equal(off.input('duimp_padrao').placeholder,'');
  assert.match(off.input('duimp_padrao').title,/Não consegui ler do DaVinci/);
  const b=off.cell('condicao_especial').querySelector('button');assert.equal(b.disabled,true);assert.equal(b.textContent,'—');
});

test('M-74/M-123: the Condição de venda window (ex-Condição especial) adds and removes the product rule, like the one in Segmentos',async()=>{
  const e=await rulesEditor(fullProduct());
  e.cell('condicao_especial').querySelector('button').click();
  const janela=()=>e.document.getElementById('p2-condicao-dialog');
  assert.ok(janela());assert.equal(janela().getAttribute('role'),'dialog');assert.equal(janela().parentElement,e.document.body);
  assert.equal(janela().getAttribute('aria-label'),'Condição de venda do produto');
  assert.equal(janela().querySelector('h2').textContent,'Condição de venda · dg053');
  assert.match(janela().textContent,/Nenhuma condição de venda vigente\./);
  assert.doesNotMatch(janela().textContent,/condição especial/i);
  // Sem o Até: não vai ao DaVinci.
  const campo=n=>janela().querySelector(`[name=${n}]`);
  campo('p2_condicao_de').value='2026-11-26';
  janela().querySelector('[data-p2-condicao-add]').click();await ticks();
  assert.equal(e.calls.length,1);assert.match(janela().querySelector('[data-p2-condicao-msg]').textContent,/Preencha De e Até/);
  campo('p2_condicao_ate').value='2026-11-30';campo('p2_condicao_piso').value='5';
  janela().querySelector('[data-p2-condicao-add]').click();await ticks();
  // As rotas continuam as de sempre (/condicoes): só o nome na tela mudou.
  assert.deepEqual(e.calls.at(-1),{url:'/api/produto-regras/dg053.sp/condicoes?categoria=Malas',method:'POST',body:{pedido_de:'2026-11-26',pedido_ate:'2026-11-30',piso:'0.0500'},credentials:'same-origin'});
  assert.match(janela().querySelector('[data-p2-condicao-msg]').textContent,/Condição adicionada/);
  assert.match(janela().textContent,/1 condição vigente/);assert.match(janela().textContent,/26\/11\/2026 até 30\/11\/2026 · margem mínima 5%/);
  assert.equal(e.cell('condicao_especial').querySelector('button').textContent,'até 30/11 · piso 5%');
  // Remover: DELETE e relê.
  janela().querySelector('[data-p2-condicao-del="c1"]').click();await ticks();
  assert.deepEqual(e.calls.slice(-2).map(c=>[c.method,c.url]),[['DELETE','/api/produto-regras/dg053.sp/condicoes/c1?categoria=Malas'],['GET','/api/produto-regras/dg053.sp?categoria=Malas']]);
  assert.match(janela().textContent,/Nenhuma condição de venda vigente/);assert.equal(e.cell('condicao_especial').querySelector('button').textContent,'—');
  // Abrir a janela não salvou o produto; Fechar tira a janela (o Fechar dela continua embaixo).
  assert.equal(e.requests.length,0);
  assert.ok(janela().querySelector('.form-footer [data-p2-condicao-fechar]'));
  janela().querySelector('[data-p2-condicao-fechar]').click();
  assert.equal(janela(),null);
});

// M-73 (26/11/2026): Centro de custo, Categoria, Categoria de venda e Tag de envio na linha 2 (colunas
// 1 a 4). Caixa branca com o valor e a setinha; o menu tem um checkbox por linha, só um marcado, com as
// opções lidas NA HORA das rotas do DaVinci/ERP. Só o administrador troca; funciona no modo Consulta;
// nada disso vai no "Salvar produto".
const centrosM73=[{id:'CEL',nome:'Celular',fixo:true,segment_id:'R-CEL'},{id:'ELE',nome:'Eletro',fixo:true,segment_id:'R-ELE'},{id:'MAL',nome:'Mala',fixo:true,segment_id:'R-MAL'},{id:'BRI',nome:'Brinquedos',fixo:false,segment_id:null}];
const listasM73={categorias:['Acessórios','Celular','Celular Kit','Eletro','Eletro Kit','Insumos','Mala','Mala Kit'],tags_envio:['.cd','.ci','.pi','.ra','.sa','.sp']};
const opcoesCelular=[['S-ACE','Acessórios'],['S-DIV','Diversos'],['S-REG','Regular'],['S-ROB','Robusto'],['S-APP','Apple']].map(([segment_id,nome],i)=>({segment_id,nome,product_type:i+1}));
const linhaUranyx={id:'L19',nome:'Uranyx F105',codigos:['dg019','dg020'],departamento:'Celular',centro_custo_id:'CEL',centro_custo:'Celular',segment_id:'S-REG',categoria_venda:'Regular',categoria_venda_ativa:true,product_type:3,opcoes:opcoesCelular};
// O exemplo do pedido: "Uranyx F105 12.64 - Preto + Óculos" (dg019.ra+a020.ra).
const kitUranyx=(extra={})=>fullProduct({sku:'dg019.ra+a020.ra',name:'Uranyx F105 12.64 - Preto + Óculos',category:{version:1,id:'c2',path:[{name:'Celular Kit'}]},price_table:{line:'dg019,dg020',line_name:'Uranyx F105',department:'Celular',pricing_id:'L19'},...extra});
const regrasUranyx=(extra={})=>({...regrasVazias,sku:'dg019.ra+a020.ra',sku_base:'dg019+a020',centro_custo_id:null,centro_custo:null,centro_custo_herdado:{id:'CEL',nome:'Celular'},centro_custo_origem:'do departamento da linha da Tabela de Preços',linha:JSON.parse(JSON.stringify(linhaUranyx)),...extra});
const categoriasM73=[{id:'c1',name:'Malas',path:'Malas',status:'active'},{id:'c2',name:'Celular Kit',path:'Celular Kit',status:'active'},{id:'c3',name:'Celular',path:'Celular',status:'active'}];
const m73Paths=['/api/produto-regras/','/api/centros-custo','/api/produto-cadastros/listas','/api/produto-cadastros/cores','/api/produto-cadastros/condicoes','/api/produto-cadastros/composicoes','/api/produto-cadastros/modelos','/api/pricing/products/','/api/produtos/trocar-tag','/api/erp-local/catalog/bulk-category'];
// O produto como o /api/erp-local/state do servidor manda (api.py, light_product): sem a linha da
// Tabela de Preços (pricing_id), só o departamento; a categoria só com o id.
const produtoLeve=p=>{
  const {details={},tax,structure,price_table,origin,images,category,...rest}=p;
  const out={...rest,details:Object.fromEntries(['version','status','gtin','tags','brand','stock_min','unit'].filter(k=>![undefined,null,''].includes(details[k])&&!(Array.isArray(details[k])&&!details[k].length)).map(k=>[k,details[k]])),light:true};
  if(price_table?.department)out.price_table={department:price_table.department};
  if(category?.id)out.category={id:category.id,version:category.version??0};
  return out;
};
// `leve`: como o servidor de verdade, o /state relido traz o produto leve e o /full, o inteiro; e o
// DaVinci só acha a linha quando o endereço a leva.
// M-208/M-210 (01/12/2026): a Composição e o Produto modelo do produto como o servidor
// (services/produto_composicao): a escolhida (guardada aqui em `_composicao` / `_produto_modelo`, o
// produto_regras.composicao_id / produto_modelo_id de lá); sem escolha, a composição RECONHECIDA pelo
// código no centro que vale — a estrutura igual a tudo depois da 1ª peça, sem as tags (a primeira em A–Z
// com o número na ordem) —, com a tag do produto principal em cada peça.
const TAGS_M211=['.cd','.ci','.pi','.ra','.sa','.sp'];
const semTagM211=p=>{const t=TAGS_M211.filter(t=>p.length>t.length&&p.endsWith(t)).sort((a,b)=>b.length-a.length)[0];return t?p.slice(0,-t.length):p;};
const estruturaM211=e=>{const ps=String(e||'').toLowerCase().split('+').map(x=>x.trim()).filter(Boolean).map(semTagM211);return ps.length?ps.map(p=>'+'+p).join(''):null;};
const naturalM211=(a,b)=>a.nome.localeCompare(b.nome,'pt-BR',{numeric:true,sensitivity:'base'});
function porCentroComoServidor(data,box){
  const pecas=String(data.sku||'').toLowerCase().split('+'),tag=TAGS_M211.find(t=>pecas[0].length>t.length&&pecas[0].endsWith(t))||null;
  const resto=pecas.length>1&&pecas.slice(1).every(Boolean)?pecas.slice(1).map(p=>'+'+semTagM211(p)).join(''):null;
  const centro=data.centro_custo_id||data.centro_custo_herdado?.id||null;
  const comTag=e=>e&&tag?e.split('+').slice(1).map(p=>'+'+p+tag).join(''):e;
  let c=box.composicoes.find(x=>x.id===data._composicao)||null,origem=c?'escolhida':null;
  if(!c&&centro&&resto){c=box.composicoes.filter(x=>x.centro_custo_id===centro&&estruturaM211(x.estrutura)===resto).sort(naturalM211)[0]||null;origem=c?'reconhecida':null;}
  const m=box.modelos.find(x=>x.id===data._produto_modelo)||null;
  return {composicao_id:c?.id??null,composicao:c?.nome??null,composicao_estrutura:c?comTag(estruturaM211(c.estrutura)):null,composicao_origem:origem,composicao_centro_custo_id:c?.centro_custo_id??null,composicao_centro_custo:c?.centro_custo??null,composicao_tag:tag,
    produto_modelo_id:m?.id??null,produto_modelo:m?.nome??null,produto_modelo_centro_custo_id:m?.centro_custo_id??null,produto_modelo_centro_custo:m?.centro_custo??null};
}
// O PUT de composicao_id / produto_modelo_id como o servidor (routers/produto_regras + conferir_escolha):
// o tipo certo e o centro que vale (o escolhido — também o deste PUT —, senão o herdado); null ou "" tira.
const PUT_M210=[['composicao_id','composicoes','_composicao','composicao','uma composição','Composição não encontrada: ela pode ter sido excluída em Cadastros › Produtos composição. Feche e abra o produto de novo.'],
  ['produto_modelo_id','modelos','_produto_modelo','produto_modelo','um modelo','Modelo não encontrado: ele pode ter sido excluído em Cadastros › Produtos modelo. Feche e abra o produto de novo.']];
function porCentroPutComoServidor(data,box,body){
  for(const [campo,lista,chave,code,artigo,naoAchou] of PUT_M210){
    if(!(campo in body))continue;
    const id=body[campo]||null,centro=('centro_custo_id' in body?body.centro_custo_id:data.centro_custo_id)||data.centro_custo_herdado?.id||null;
    if(id){
      const c=box[lista].find(x=>x.id===id);
      if(!c)return {status:400,body:{detail:{code:`${code}_invalid${code==='composicao'?'a':'o'}`,message:naoAchou}}};
      if(!centro)return {status:400,body:{detail:{code:`${code}_sem_centro`,message:'Escolha o centro de custo antes.'}}};
      if(c.centro_custo_id!==centro)return {status:400,body:{detail:{code:`${code}_outro_centro`,message:`Escolha ${artigo} do centro de custo ${nomesCentroM143[centro]||centro}.`}}};
    }
    data[chave]=id;
  }
  return null;
}
async function menusEditor(product,{rules=regrasUranyx(),status=200,consulta,centros=centrosM73,listas=listasM73,cores=[],condicoes=[],composicoes=[],modelos=[],previa,troca,patch,bulk,renomeia=true,leve=false,others=[]}={}){
  const products=[product,...others];
  const ctx=await setup({products,categories:categoriasM73,...(consulta?{consulta}:{})});
  const w=ctx.dom.window,calls=[];w.HTMLElement.prototype.scrollIntoView=()=>{};
  const data=JSON.parse(JSON.stringify(rules)),plain=w.fetch;
  const reply=(st,body)=>({ok:st<400,status:st,json:async()=>JSON.parse(JSON.stringify(body??null))});
  // M-107: as cores de Cadastros › Produtos (GET /api/produto-cadastros/cores); corRecusa = a recusa do PUT.
  // M-122: as condições (GET /api/produto-cadastros/condicoes, A–Z); condicaoRecusa = a recusa do PUT;
  // segurar = uma promessa que o PUT da condição espera antes de responder (para ver a tela gravando).
  // M-211: as composições e os modelos de Cadastros › Produtos (GET /composicoes e /modelos, na ordem dada:
  // a tela é que garante a ordem); porCentroRecusa = a recusa do PUT deles.
  const box={centros,listas,cores,corRecusa:null,condicoes,condicaoRecusa:null,segurar:null,vendaRecusa:null,composicoes,modelos,porCentroRecusa:null};
  w.fetch=async(url,options={})=>{
    url=String(url);const path=url.split('?')[0],method=options.method||'GET',body=options.body?JSON.parse(options.body):undefined;
    if(leve&&path==='/api/erp-local/state'){const snap=await (await plain(url,options)).json();return reply(200,{...snap,products:snap.products.map(produtoLeve)});}
    if(leve&&path==='/api/erp-local/products/'+encodeURIComponent(products[0].sku)+'/full')return reply(200,products[0]);
    if(!m73Paths.some(p=>path.startsWith(p)))return plain(url,options);
    // A chamada da LISTA (M-114…M-116) tem os testes dela; aqui, só o que o cadastro chama.
    if(path==='/api/produto-regras/lista')return reply(404,{});
    calls.push({url,path,method,body,credentials:options.credentials,headers:options.headers||{}});
    if(path.startsWith('/api/produto-regras/')){
      if(status>=400)return reply(status,{});
      // M-143: a categoria de venda do produto sem linha, como o servidor (vendaRecusa = a recusa do PUT).
      if(method==='PUT'&&'categoria_venda_id' in body){
        if(box.vendaRecusa)return reply(box.vendaRecusa.status,box.vendaRecusa.body);
        const cv=categoriaVendaComoServidor(data),id=body.categoria_venda_id||null;
        if(data.linha)return reply(409,{detail:{code:'categoria_venda_da_linha',message:cv.caso==='linha_outro_centro'?cv.nota:'Este produto tem linha na Tabela de Preços: a categoria de venda é a da linha inteira (troque pela linha, com confirmação).'}});
        if(id&&!cv.opcoes.some(o=>o.segment_id===id))return reply(400,{detail:{code:'categoria_venda_invalida',message:`Essa categoria de venda não é de ${cv.tabela} (o centro de custo do produto). Feche e abra o produto de novo.`}});
        data.categoria_venda_id=id;
      }
      let avisos=[];
      if(method==='PUT'&&'centro_custo_id' in body){avisos=centroComoServidorM143(data,body.centro_custo_id);const c=box.centros.find(c=>c.id===body.centro_custo_id);data.centro_custo_id=c?c.id:null;data.centro_custo=c?c.nome:null;}
      if(method==='PUT'&&('composicao_id' in body||'produto_modelo_id' in body)){
        if(box.porCentroRecusa)return reply(box.porCentroRecusa.status,box.porCentroRecusa.body);
        const r=porCentroPutComoServidor(data,box,body);if(r)return reply(r.status,r.body);
      }
      if(method==='PUT'&&'cor_id' in body){if(box.corRecusa)return reply(box.corRecusa.status,box.corRecusa.body);const c=box.cores.find(c=>c.id===body.cor_id);data.cor_id=c?c.id:null;data.cor=c?c.nome:null;}
      // M-122/M-201, como o servidor: a lista inteira (condicao_ids) ou uma marca/desmarca; UMA só —
      // a lista com mais de uma, ou marcar por cima de outra, é recusada; a resposta em ordem A–Z.
      if(method==='PUT'&&('condicao_marcar' in body||'condicao_desmarcar' in body||'condicao_ids' in body)){
        if(box.segurar)await box.segurar;
        if(box.condicaoRecusa)return reply(box.condicaoRecusa.status,box.condicaoRecusa.body);
        const umaSo=()=>reply(400,{detail:{code:'condicao_uma_so',message:'Escolha uma condição só.'}});
        let ids=new Set(data.condicao_ids||[]);
        if('condicao_ids' in body){if(new Set(body.condicao_ids).size>1)return umaSo();ids=new Set(body.condicao_ids);}
        if(body.condicao_desmarcar)ids.delete(body.condicao_desmarcar);
        if(body.condicao_marcar&&!ids.has(body.condicao_marcar)){if(ids.size)return umaSo();ids.add(body.condicao_marcar);}
        const marcadas=box.condicoes.filter(c=>ids.has(c.id));data.condicao_ids=marcadas.map(c=>c.id);data.condicao_nomes=marcadas.map(c=>c.nome);
      }
      if(leve&&!new URLSearchParams(url.split('?')[1]||'').get('linha'))return reply(200,comoServidorM142({...data,linha:null,centro_custo_herdado:null,centro_custo_origem:null}));
      return reply(200,{...comoServidorM142(data),...porCentroComoServidor(data,box),avisos});
    }
    if(path==='/api/centros-custo')return reply(200,box.centros);
    if(path==='/api/produto-cadastros/listas')return reply(200,box.listas);
    if(path==='/api/produto-cadastros/cores')return reply(200,{cores:box.cores});
    if(path==='/api/produto-cadastros/condicoes')return reply(200,{condicoes:box.condicoes});
    if(path==='/api/produto-cadastros/composicoes'||path==='/api/produto-cadastros/modelos'){
      const chave=path.endsWith('/modelos')?'modelos':'composicoes',centro=new URLSearchParams(url.split('?')[1]||'').get('centro_custo_id');
      return reply(200,{[chave]:box[chave].filter(c=>!centro||c.centro_custo_id===centro)});
    }
    if(path.startsWith('/api/pricing/products/')){
      const r=patch?.(body);if(r)return reply(r.status,r.body);
      const o=data.linha.opcoes.find(o=>o.product_type===body.product_type);Object.assign(data.linha,{segment_id:o.segment_id,categoria_venda:o.nome,product_type:o.product_type});
      return reply(200,{id:data.linha.id,product_type:o.product_type});
    }
    if(path==='/api/produtos/trocar-tag/previa'){const r=previa(body);return reply(r.status||200,r.body);}
    if(path==='/api/produtos/trocar-tag'){
      const r=troca(body);
      const ok=(r.body?.itens||[]).find(i=>i.estado==='ok');
      if(ok&&renomeia)products[0]={...products[0],sku:ok.novo};
      return reply(r.status||200,r.body);
    }
    // A rota do "Alterar categoria" (Configuração em massa): o ERP grava e a lista relida já mostra.
    const r=bulk?.(body);if(r)return reply(r.status,r.body);
    const c=categoriasM73.find(c=>c.name===body.category);products[0]={...products[0],category:{version:2,id:c.id,path:[{name:c.name}]}};
    return reply(200,{changed:1,skipped:[],message:'Categoria alterada em 1 produto'});
  };
  ctx.document.querySelector('nav [data-page=products]').click();ctx.document.querySelector(`[data-edit-product="${product.sku}"]`).click();
  await ticks();
  const d=ctx.document,cell=campo=>d.querySelector(`[data-campo=${campo}]`),caixa=campo=>cell(campo).querySelector('[data-p2-menu]');
  const abrir=async campo=>{caixa(campo).click();await ticks();return cell(campo).querySelector('[data-p2-menu-box]');};
  const opcoes=campo=>[...cell(campo).querySelectorAll('[data-p2-menu-opcao]')].map(i=>[i.closest('label').textContent,i.checked]);
  const marcar=async(campo,valor)=>{const i=[...cell(campo).querySelectorAll('[data-p2-menu-opcao]')].find(i=>i.closest('label').textContent===valor);assert.ok(i,`opção ${valor}`);i.click();await ticks(10);};
  return {...ctx,w,calls,data,box,products,cell,caixa,abrir,opcoes,marcar,notice:()=>d.getElementById('notice').textContent,mine:p=>calls.filter(c=>c.path===p||c.path.startsWith(p))};
}

test('M-73: row 2 starts with Centro de custo, Categoria, Categoria de venda and Tag de envio, each a white box with the value and an arrow',async()=>{
  const e=await menusEditor(kitUranyx());
  // O DaVinci recebe a linha (pricing_id) e a categoria do ERP para devolver o herdado e a categoria de venda.
  assert.deepEqual(e.mine('/api/produto-regras/').map(c=>[c.method,c.url]),[['GET','/api/produto-regras/dg019.ra%2Ba020.ra?linha=L19&categoria=Celular+Kit']]);
  const row=['centro_custo','categoria','categoria_venda','tag_envio'].map(c=>e.cell(c));
  assert.deepEqual(row.map(c=>c.querySelector('label').firstChild.textContent),['Centro de custo *','Categoria *','Categoria de venda *','Tag de envio *']);
  // O exemplo do pedido: Celular | Celular Kit | Regular | .ra.
  assert.deepEqual(row.map(c=>c.querySelector('[data-p2-menu] span').textContent),['Celular','Celular Kit','Regular','.ra']);
  for(const c of row){const b=c.querySelector('[data-p2-menu]');assert.equal(b.type,'button');assert.equal(b.disabled,false,c.dataset.campo);assert.equal(b.getAttribute('aria-haspopup'),'true');assert.ok(b.querySelector('svg.p2-menu-seta'));assert.equal(b.name,'');}
  // Em branco, o centro é o departamento (em cinza), com a origem na dica.
  assert.ok(e.caixa('centro_custo').classList.contains('is-herdado'));
  assert.match(e.caixa('centro_custo').title,/Em branco: usa Celular \(do departamento da linha da Tabela de Preços\)/);
  // M-143: a dica é a nota do caso que o DaVinci leu (com linha: a linha inteira, muda o preço).
  assert.equal(e.caixa('categoria_venda').title,'Categorias de Contas Celular. Vale para a linha inteira da Tabela de Preços e muda o preço (pede confirmação).');
  // Nenhum menu aberto até clicar; os centros só são lidos ao abrir.
  assert.equal(e.document.querySelector('[data-p2-menu-box]'),null);assert.equal(e.mine('/api/centros-custo').length,0);
  // Produto sem tag mostra "—".
  const z=await menusEditor(fullProduct({sku:'z2821',price_table:null}),{rules:{...regrasUranyx(),sku:'z2821',sku_base:'z2821',linha:null,centro_custo_herdado:null,centro_custo_origem:null}});
  assert.equal(z.caixa('tag_envio').textContent,'—');assert.equal(z.caixa('centro_custo').textContent,'—');
});

test('M-73: Centro de custo reads Cadastros › Centro de custo when it opens, keeps one checked, saves for the product and unchecking goes back to the department',async()=>{
  const e=await menusEditor(kitUranyx());
  const menu=await e.abrir('centro_custo');
  assert.equal(menu.getAttribute('role'),'dialog');assert.equal(e.caixa('centro_custo').getAttribute('aria-expanded'),'true');
  assert.equal(e.mine('/api/centros-custo').length,1);assert.equal(e.mine('/api/centros-custo')[0].credentials,'same-origin');
  // Um item por linha, só o atual marcado; "Brinquedos" (criado em Cadastros › Centro de custo) aparece.
  assert.deepEqual(e.opcoes('centro_custo'),[['Celular',true],['Eletro',false],['Mala',false],['Brinquedos',false]]);
  assert.match(menu.textContent,/Em branco: usa Celular/);
  await e.marcar('centro_custo','Brinquedos');
  assert.deepEqual(e.calls.at(-1),{url:'/api/produto-regras/dg019.ra%2Ba020.ra?linha=L19&categoria=Celular+Kit',path:'/api/produto-regras/dg019.ra%2Ba020.ra',method:'PUT',body:{centro_custo_id:'BRI'},credentials:'same-origin',headers:e.calls.at(-1).headers});
  assert.equal(e.caixa('centro_custo').textContent,'Brinquedos');assert.ok(!e.caixa('centro_custo').classList.contains('is-herdado'));
  assert.equal(e.document.querySelector('[data-p2-menu-box]'),null,'o menu fecha depois de gravar');
  assert.match(e.notice(),/Centro de custo de dg019\+a020: Brinquedos/);
  // Centro diferente do departamento da linha: a Categoria de venda trava, dizendo de quem é a linha.
  assert.equal(e.caixa('categoria_venda').disabled,true);assert.match(e.caixa('categoria_venda').title,/A linha da Tabela de Preços é do Celular/);
  // Lido de novo a cada abertura: um centro criado agora aparece; desmarcar o escolhido volta ao departamento.
  e.box.centros=[...centrosM73,{id:'PAP',nome:'Papelaria',fixo:false,segment_id:null}];
  await e.abrir('centro_custo');
  assert.equal(e.mine('/api/centros-custo').length,2);
  assert.deepEqual(e.opcoes('centro_custo').filter(([,on])=>on),[['Brinquedos',true]]);
  assert.ok(e.opcoes('centro_custo').some(([n])=>n==='Papelaria'));
  await e.marcar('centro_custo','Brinquedos');
  assert.deepEqual(e.calls.at(-1).body,{centro_custo_id:null});
  assert.equal(e.caixa('centro_custo').textContent,'Celular');assert.ok(e.caixa('centro_custo').classList.contains('is-herdado'));
  assert.match(e.notice(),/em branco: volta a usar o departamento \(Celular\)/);
  assert.equal(e.caixa('categoria_venda').disabled,false);
  // Marcar o que já vale (o departamento) não grava nada.
  const antes=e.calls.length;await e.abrir('centro_custo');await e.marcar('centro_custo','Celular');
  assert.equal(e.calls.filter(c=>c.method==='PUT').length,e.calls.slice(0,antes).filter(c=>c.method==='PUT').length);
  // Nada disto vai no "Salvar produto" nem deixa o cadastro "sujo".
  assert.equal(mudouM362(e),false);
  fecharCadastro(e.document,{mexe:true});await ticks();
  assert.deepEqual(e.requests.map(r=>r.kind),['product.update']);
  const sent=e.requests[0].payload;assert.equal('category' in sent,false);
  for(const k of ['centro_custo','centro_custo_id','categoria','categoria_venda','tag_envio','product_category'])assert.equal(k in sent.data,false,k);
});

test('M-73: Categoria uses the "Alterar categoria" route for this one SKU, also in modo Consulta, and shows the refusal as the ERP says it',async()=>{
  let recusa=null;
  const e=await menusEditor(kitUranyx(),{consulta:{active:true},bulk:()=>recusa});
  assert.ok(e.document.querySelector('#product-edit-form.read-only'));
  assert.equal(e.caixa('categoria').disabled,false);
  const lidas=e.mine('/api/produto-cadastros/listas').length;
  await e.abrir('categoria');
  assert.equal(e.mine('/api/produto-cadastros/listas').length,lidas+1,'lida de novo ao abrir');
  assert.deepEqual(e.opcoes('categoria'),listasM73.categorias.map(n=>[n,n==='Celular Kit']));
  await e.marcar('categoria','Celular');
  const bulk=e.mine('/api/erp-local/catalog/bulk-category');
  assert.equal(bulk.length,1);assert.deepEqual(bulk[0].body,{skus:['dg019.ra+a020.ra'],category:'Celular'});assert.equal(bulk[0].headers['X-ERP-Local'],'1');
  assert.equal(e.requests.length,0,'nenhum comando do cadastro (o modo Consulta trava os outros)');
  assert.match(e.notice(),/Categoria de dg019\.ra\+a020\.ra trocada para Celular/);
  assert.equal(e.caixa('categoria').textContent,'Celular');
  // O DaVinci relê o herdado com a categoria nova.
  assert.equal(e.calls.filter(c=>c.path.startsWith('/api/produto-regras/')).at(-1).url,'/api/produto-regras/dg019.ra%2Ba020.ra?linha=L19&categoria=Celular');
  // Recusa do ERP: a mensagem como veio.
  recusa={status:422,body:{code:'category_unknown',message:'Categoria não encontrada no ERP: Insumos. Escolha uma categoria cadastrada.'}};
  await e.abrir('categoria');await e.marcar('categoria','Insumos');
  assert.equal(e.notice(),'Categoria não encontrada no ERP: Insumos. Escolha uma categoria cadastrada.');
  assert.equal(e.caixa('categoria').textContent,'Celular');
  // Fora do modo Consulta, com o cadastro mexido e não salvo, pergunta antes (M-362; a troca relê a tela).
  const f=await menusEditor(kitUranyx());
  const nome=f.document.querySelector('[name=name]');nome.value='mexi';nome.dispatchEvent(new f.w.Event('input',{bubbles:true}));
  await f.abrir('categoria');await f.marcar('categoria','Celular');
  assert.equal(f.mine('/api/erp-local/catalog/bulk-category').length,0);assert.equal(f.document.querySelector('#p2-sair h2').textContent,'Salvar as alterações?');
});

test('M-73: after the Categoria changes, the rules are read again with the whole product (the light screen state has no line), so Categoria de venda and Centro de custo stay right',async()=>{
  let pula=null;
  const e=await menusEditor(kitUranyx(),{leve:true,bulk:()=>pula});
  const regras=()=>e.mine('/api/produto-regras/').map(c=>c.url);
  assert.equal(e.caixa('categoria_venda').textContent,'Regular');
  await e.abrir('categoria');await e.marcar('categoria','Celular');await ticks(20);
  assert.equal(e.mine('/api/erp-local/catalog/bulk-category').length,1);
  assert.match(e.notice(),/trocada para Celular/);
  // Nenhuma leitura sem a linha: a de depois da troca já leva a linha e a categoria nova.
  assert.deepEqual(regras(),['/api/produto-regras/dg019.ra%2Ba020.ra?linha=L19&categoria=Celular+Kit','/api/produto-regras/dg019.ra%2Ba020.ra?linha=L19&categoria=Celular']);
  assert.equal(e.caixa('categoria').textContent,'Celular');
  assert.equal(e.caixa('categoria_venda').textContent,'Regular');assert.equal(e.caixa('categoria_venda').disabled,false);
  assert.doesNotMatch(e.caixa('categoria_venda').title,/Produto sem linha/);
  assert.equal(e.caixa('centro_custo').textContent,'Celular');assert.match(e.caixa('centro_custo').title,/da linha da Tabela de Preços/);
  // O ERP pula ("Já está nesta categoria"): o mesmo caminho, a linha continua.
  pula={status:200,body:{changed:0,skipped:[{sku:'dg019.ra+a020.ra',reason:'Já está nesta categoria'}],message:'Nada alterado'}};
  await e.abrir('categoria');await e.marcar('categoria','Celular Kit');await ticks(20);
  assert.match(e.notice(),/Já está nesta categoria/);
  assert.ok(regras().length>=3);
  for(const u of regras())assert.match(u,/\?linha=L19&/,u);
  assert.equal(e.caixa('categoria_venda').textContent,'Regular');assert.equal(e.caixa('categoria_venda').disabled,false);
});

// M-204 (01/12/2026): o menu Categoria só com as categorias do centro de custo que vale no produto. O
// /listas com o campo `categorias_centro` da M-203 (a carga das 8: Acessórios, Celular e Celular Kit =
// Celular; Eletro e Eletro Kit = Eletro; Insumos = Insumos; Mala e Mala Kit = Mala).
const centroM204={'Acessórios':'CEL','Celular':'CEL','Celular Kit':'CEL','Eletro':'ELE','Eletro Kit':'ELE','Insumos':'INS','Mala':'MAL','Mala Kit':'MAL'};
const nomeCentroM204={CEL:'Celular',ELE:'Eletro',INS:'Insumos',MAL:'Mala'};
const listasM204=()=>({...listasM73,categorias_centro:listasM73.categorias.map(nome=>({nome,centro_custo_id:centroM204[nome],centro_custo:nomeCentroM204[centroM204[nome]]}))});
const centrosM204=[...centrosM73,{id:'INS',nome:'Insumos',fixo:false,segment_id:null}];
const NOTA_HOJE_M204='A mesma troca do "Alterar categoria" da Configuração, só para este produto.';
// O exemplo do pedido: dg115.ci+a004.ci, sem linha, categoria "Celular Kit" → Centro de custo Celular herdado.
const dg115M204=(categoria='Celular Kit')=>fullProduct({sku:'dg115.ci+a004.ci',name:'Uranyx dg115 + capa a004',price_table:null,category:categoria?{version:1,id:{'Celular Kit':'c2','Celular':'c3'}[categoria]||'c9',path:[{name:categoria}]}:null});
const regrasDg115M204=(extra={})=>({...regrasVazias,sku:'dg115.ci+a004.ci',sku_base:'dg115+a004',centro_custo_id:null,centro_custo:null,centro_custo_herdado:{id:'CEL',nome:'Celular'},centro_custo_origem:'da categoria Celular Kit',linha:null,...extra});
const notasM204=menu=>[...menu.querySelectorAll('.p2-menu-nota')].map(p=>p.textContent);

test('M-204: dg115.ci+a004.ci (Celular herdado, "Celular Kit") — the Categoria menu shows only Acessórios, Celular and Celular Kit, with the new note below today\'s, in the menu standard',async()=>{
  const e=await menusEditor(dg115M204(),{rules:regrasDg115M204(),listas:listasM204(),centros:centrosM204});
  assert.equal(e.caixa('centro_custo').textContent,'Celular');assert.ok(e.caixa('centro_custo').classList.contains('is-herdado'));
  // A caixa como hoje: liberada, com a categoria atual e a dica de hoje.
  assert.equal(e.caixa('categoria').disabled,false);assert.equal(e.caixa('categoria').textContent,'Celular Kit');
  assert.equal(e.caixa('categoria').title,'A categoria do produto no ERP (a do filtro Categoria e do "Alterar categoria" da Configuração).');
  // O centro de cada categoria é lido ao abrir o produto (para travar a caixa) e de novo ao abrir o menu.
  const lidas=e.mine('/api/produto-cadastros/listas');
  assert.ok(lidas.length>=1);assert.equal(lidas.at(-1).credentials,'same-origin');assert.equal(lidas.at(-1).method,'GET');
  const menu=await e.abrir('categoria');
  assert.equal(e.mine('/api/produto-cadastros/listas').length,lidas.length+1,'lida de novo ao abrir');
  assert.deepEqual(e.opcoes('categoria'),[['Acessórios',false],['Celular',false],['Celular Kit',true]]);
  // A nota de hoje fica; a nova logo abaixo; sem aviso (a categoria atual é do centro). Cinza pequeno da nota, sem cor nova.
  assert.deepEqual(notasM204(menu),[NOTA_HOJE_M204,'Só as categorias do centro de custo Celular.']);
  assert.equal(menu.querySelector('.p2-menu-nota.erro,[role=alert]'),null);
  // O padrão dos menus (o CSS de verdade): opções de 12px em linhas de 24px, caixinha de 16px azul; a nota no cinza de 11px.
  withRealCss(e.document);
  const linha=menu.querySelector('label.p2-menu-linha'),css=e.w.getComputedStyle(linha),cx=e.w.getComputedStyle(linha.querySelector('input[type=checkbox]'));
  assert.equal(css.fontSize,'12px');assert.deepEqual([css.paddingTop,css.lineHeight,css.paddingBottom],['4px','16px','4px']);
  assert.equal(cx.width,'16px');assert.equal(cx.height,'16px');assert.equal(cx.accentColor,'var(--tema-caixa)');
  for(const p of menu.querySelectorAll('.p2-menu-nota')){const n=e.w.getComputedStyle(p);assert.deepEqual([n.fontSize,n.color],['11px','rgb(107, 114, 128)']);}
  // Trocar continua pela rota do "Alterar categoria" (um SKU só).
  await e.marcar('categoria','Acessórios');
  assert.deepEqual(e.mine('/api/erp-local/catalog/bulk-category').map(c=>c.body),[{skus:['dg115.ci+a004.ci'],category:'Acessórios'}]);
});

test('M-204: the chosen centro wins over the inherited one; a current category of another centro gets the notice on top and nothing changes by itself',async()=>{
  // O exemplo do pedido: centro Celular (escolhido) e categoria Eletro.
  const e=await menusEditor(dg115M204('Eletro'),{rules:regrasDg115M204({centro_custo_id:'CEL',centro_custo:'Celular',centro_custo_herdado:{id:'ELE',nome:'Eletro'},centro_custo_origem:'da categoria Eletro'}),listas:listasM204(),centros:centrosM204});
  assert.equal(e.caixa('centro_custo').textContent,'Celular');assert.equal(e.caixa('categoria').textContent,'Eletro');
  const menu=await e.abrir('categoria');
  assert.deepEqual(e.opcoes('categoria'),[['Acessórios',false],['Celular',false],['Celular Kit',false]]);
  // O aviso no alto, acima das notas, no mesmo cinza pequeno (não é o quadro de erro).
  assert.deepEqual(notasM204(menu),['A categoria atual Eletro é do centro Eletro.',NOTA_HOJE_M204,'Só as categorias do centro de custo Celular.']);
  assert.equal(menu.firstElementChild.textContent,'A categoria atual Eletro é do centro Eletro.');
  assert.equal(menu.querySelector('.p2-menu-nota.erro,[role=alert]'),null);
  // Nada troca sozinho: nenhuma gravação e a caixa segue com a categoria atual.
  assert.equal(e.mine('/api/erp-local/catalog/bulk-category').length,0);assert.equal(e.calls.filter(c=>c.method!=='GET').length,0);
  assert.equal(e.caixa('categoria').textContent,'Eletro');
  // Comparado pelo id: um centro com o mesmo nome e outro id não conta como o do produto.
  const f=await menusEditor(dg115M204(),{rules:regrasDg115M204({centro_custo_herdado:{id:'CEL-2',nome:'Celular'}}),listas:listasM204(),centros:centrosM204});
  const m2=await f.abrir('categoria');
  assert.deepEqual(f.opcoes('categoria'),[]);
  assert.deepEqual(notasM204(m2),['A categoria atual Celular Kit é do centro Celular.',NOTA_HOJE_M204,'Só as categorias do centro de custo Celular.']);
});

test('M-204: a centro with no category (a new "Brinquedos" chosen on the product) — empty menu with the centro note and without the false "Nenhuma categoria" line',async()=>{
  const centros=[...centrosM204,{id:'BRQ',nome:'Brinquedos',fixo:false,segment_id:null}];
  const e=await menusEditor(dg115M204(),{rules:regrasDg115M204({centro_custo_id:'BRQ',centro_custo:'Brinquedos'}),listas:listasM204(),centros});
  assert.equal(e.caixa('centro_custo').textContent,'Brinquedos');
  assert.equal(e.caixa('categoria').disabled,false);assert.equal(e.caixa('categoria').textContent,'Celular Kit');
  const menu=await e.abrir('categoria');
  assert.deepEqual(e.opcoes('categoria'),[]);
  // Há 8 categorias (de outros centros): a frase de vazio de hoje seria falsa; a nota do centro explica.
  assert.deepEqual(notasM204(menu),['A categoria atual Celular Kit é do centro Celular.',NOTA_HOJE_M204,'Só as categorias do centro de custo Brinquedos.']);
  assert.doesNotMatch(menu.textContent,/Nenhuma/);
  assert.equal(e.mine('/api/erp-local/catalog/bulk-category').length,0);
  // Sem o centro das categorias (o /listas antigo), a frase de vazio de hoje continua no menu vazio.
  const f=await menusEditor(dg115M204(),{rules:regrasDg115M204(),listas:{...listasM73,categorias:[]},centros:centrosM204});
  const m2=await f.abrir('categoria');
  assert.deepEqual(f.opcoes('categoria'),[]);
  assert.equal(notasM204(m2).at(-1),'Nenhuma categoria em Cadastros › Produtos categoria.');
});

test('M-204: changing or unchecking the Centro de custo makes the Categoria menu follow the new centro at once, without reloading and without touching the category',async()=>{
  const e=await menusEditor(dg115M204(),{rules:regrasDg115M204(),listas:listasM204(),centros:centrosM204});
  const form=e.document.querySelector('#product-edit-form');
  await e.abrir('centro_custo');await e.marcar('centro_custo','Mala');
  assert.deepEqual(e.calls.filter(c=>c.method==='PUT').map(c=>c.body),[{centro_custo_id:'MAL'}]);
  assert.equal(e.caixa('centro_custo').textContent,'Mala');
  // A categoria não muda nem some; a caixa segue liberada.
  assert.equal(e.caixa('categoria').textContent,'Celular Kit');assert.equal(e.caixa('categoria').disabled,false);
  let menu=await e.abrir('categoria');
  assert.deepEqual(e.opcoes('categoria'),[['Mala',false],['Mala Kit',false]]);
  assert.deepEqual(notasM204(menu),['A categoria atual Celular Kit é do centro Celular.',NOTA_HOJE_M204,'Só as categorias do centro de custo Mala.']);
  // Desmarcar o escolhido volta ao herdado (Celular): o menu volta junto.
  e.document.body.click();await ticks();
  await e.abrir('centro_custo');await e.marcar('centro_custo','Mala');
  assert.deepEqual(e.calls.filter(c=>c.method==='PUT').at(-1).body,{centro_custo_id:null});
  assert.equal(e.caixa('centro_custo').textContent,'Celular');
  menu=await e.abrir('categoria');
  assert.deepEqual(e.opcoes('categoria'),[['Acessórios',false],['Celular',false],['Celular Kit',true]]);
  assert.deepEqual(notasM204(menu),[NOTA_HOJE_M204,'Só as categorias do centro de custo Celular.']);
  // Sem recarregar a tela (o mesmo formulário, com o que estava) e sem trocar a categoria.
  assert.equal(e.document.querySelector('#product-edit-form'),form);assert.ok(form.isConnected);
  assert.equal(e.mine('/api/erp-local/catalog/bulk-category').length,0);
  assert.equal(e.caixa('categoria').textContent,'Celular Kit');
});

test('M-204: a product with no centro (Centro de custo "—") gets the Categoria box locked grey with "Escolha o centro de custo antes." and it does not open; choosing a centro unlocks it',async()=>{
  const semCentro=regrasDg115M204({sku:'zsc01',sku_base:'zsc01',centro_custo_herdado:null,centro_custo_origem:null});
  const e=await menusEditor(fullProduct({sku:'zsc01',name:'Sem categoria',price_table:null,category:null}),{rules:semCentro,listas:listasM204(),centros:centrosM204});
  assert.equal(e.caixa('centro_custo').textContent,'—');
  const box=e.caixa('categoria');
  assert.equal(box.textContent,'Sem categoria');assert.equal(box.disabled,true);
  assert.equal(box.title,'Escolha o centro de custo antes.');
  // Fundo cinza da caixa travada (o CSS de verdade), como a Categoria de venda travada.
  withRealCss(e.document);assert.equal(e.w.getComputedStyle(box).backgroundColor,'rgb(246, 247, 249)');
  assert.equal(e.caixa('categoria_venda').disabled,true);
  const lidas=e.mine('/api/produto-cadastros/listas').length;
  box.click();await ticks();
  assert.equal(e.cell('categoria').querySelector('[data-p2-menu-box]'),null,'não abre');
  assert.equal(e.mine('/api/produto-cadastros/listas').length,lidas);
  // Escolheu o centro: a caixa libera na hora e o menu segue o centro escolhido.
  await e.abrir('centro_custo');await e.marcar('centro_custo','Insumos');
  assert.equal(e.caixa('categoria').disabled,false);
  assert.equal(e.caixa('categoria').title,'A categoria do produto no ERP (a do filtro Categoria e do "Alterar categoria" da Configuração).');
  const menu=await e.abrir('categoria');
  assert.deepEqual(e.opcoes('categoria'),[['Insumos',false]]);
  assert.deepEqual(notasM204(menu),[NOTA_HOJE_M204,'Só as categorias do centro de custo Insumos.']);
  // Desmarcar volta ao "—": trava de novo, sem recarregar.
  e.document.body.click();await ticks();
  await e.abrir('centro_custo');await e.marcar('centro_custo','Insumos');
  assert.equal(e.caixa('centro_custo').textContent,'—');assert.equal(e.caixa('categoria').disabled,true);
  assert.equal(e.caixa('categoria').title,'Escolha o centro de custo antes.');
  // Quem não é administrador vê travado como antes, com a dica junto.
  const f=await menusEditor(fullProduct({sku:'zsc01',name:'Sem categoria',price_table:null,category:null}),{rules:{...semCentro,pode_editar:false},listas:listasM204(),centros:centrosM204});
  assert.equal(f.caixa('categoria').disabled,true);assert.equal(f.caixa('categoria').title,'Escolha o centro de custo antes.\nSó o administrador altera.');
});

test('M-204: if the centro of the categories arrives only when the menu opens (no centro on the product), the menu does not open and the box locks with the hint',async()=>{
  // Ao abrir o produto, o /listas ainda é o antigo (sem o campo); quando o menu abre, já vem com o centro.
  const semCentro=regrasDg115M204({sku:'zsc02',sku_base:'zsc02',centro_custo_herdado:null,centro_custo_origem:null});
  const e=await menusEditor(fullProduct({sku:'zsc02',name:'Sem centro',price_table:null,category:null}),{rules:semCentro,listas:listasM73,centros:centrosM204});
  assert.equal(e.caixa('categoria').disabled,false,'sem o campo novo: como hoje');
  e.box.listas=listasM204();
  e.caixa('categoria').click();await ticks();
  assert.equal(e.cell('categoria').querySelector('[data-p2-menu-box]'),null);
  assert.equal(e.caixa('categoria').disabled,true);assert.equal(e.caixa('categoria').title,'Escolha o centro de custo antes.');
});

test('M-204: options without centro (the old /listas, or no category with a centro) — the menu as today: all 8, no new note, no notice, no lock',async()=>{
  const semCampo=listasM73,semNenhum={...listasM73,categorias_centro:listasM73.categorias.map(nome=>({nome,centro_custo_id:null,centro_custo:null}))};
  for(const listas of [semCampo,semNenhum]){
    // Com centro (Eletro escolhido) e categoria de outro centro: nada de filtro, nota nova ou aviso.
    const e=await menusEditor(dg115M204(),{rules:regrasDg115M204({centro_custo_id:'ELE',centro_custo:'Eletro'}),listas,centros:centrosM204});
    const menu=await e.abrir('categoria');
    assert.deepEqual(e.opcoes('categoria'),listasM73.categorias.map(n=>[n,n==='Celular Kit']));
    assert.deepEqual(notasM204(menu),[NOTA_HOJE_M204]);
    // Sem centro no produto: sem trava (aqui o item 4 não vale).
    const s=await menusEditor(fullProduct({sku:'zsc03',name:'Sem centro',price_table:null,category:null}),{rules:regrasDg115M204({sku:'zsc03',sku_base:'zsc03',centro_custo_herdado:null,centro_custo_origem:null}),listas,centros:centrosM204});
    assert.equal(s.caixa('categoria').disabled,false);
    assert.equal(s.caixa('categoria').title,'A categoria do produto no ERP (a do filtro Categoria e do "Alterar categoria" da Configuração).');
    await s.abrir('categoria');
    assert.deepEqual(s.opcoes('categoria'),listasM73.categorias.map(n=>[n,false]));
  }
  // O /listas sem nada ao abrir o produto: também como hoje (sem trava).
  const semCentro=regrasDg115M204({sku:'zsc04',sku_base:'zsc04',centro_custo_herdado:null,centro_custo_origem:null});
  const o=await menusEditor(fullProduct({sku:'zsc04',name:'Sem centro',price_table:null,category:null}),{rules:semCentro,listas:null,centros:centrosM204});
  assert.equal(o.caixa('categoria').disabled,false);
});

// M-110/M-111 (27/11): as tags e o DUN saíram da tela; sobram as edições só de clique da Estrutura.
test('M-73: click-only edits (add or remove a part in Estrutura) also hold the Categoria and Tag de envio swaps, which reload the screen',async()=>{
  const comPeca=()=>kitUranyx({kind:'kit',structure:{version:1,mode:'virtual',components:[{sku:'demo.aparelho',quantity:'1'}],expanded:[]}});
  const casos=[
    ['pôr peça',d=>{d.querySelector('[data-product-edit-tab=structure]').click();d.querySelector('#product-edit-form [data-p2-estrutura-add]').click();}],
    ['tirar peça',d=>{d.querySelector('[data-product-edit-tab=structure]').click();d.querySelector('#product-edit-form [data-p2-estrutura-del] svg').dispatchEvent(new d.defaultView.MouseEvent('click',{bubbles:true}));}],
  ];
  for(const [nome,mexe] of casos){
    const e=await menusEditor(comPeca(),{previa:()=>{throw new Error('não pode pedir a prévia');}});
    assert.equal(mudouM362(e),false,nome);
    mexe(e.document);
    assert.equal(mudouM362(e),true,nome);
    await e.abrir('categoria');await e.marcar('categoria','Celular');
    assert.equal(e.mine('/api/erp-local/catalog/bulk-category').length,0,nome);
    // M-362: a janela "Salvar as alterações?" no lugar da recusa; Cancelar fica como está.
    e.document.querySelector('#p2-sair [data-p2-sair=""]').click();await ticks();assert.equal(mudouM362(e),true,nome);
    await e.abrir('tag_envio');await e.marcar('tag_envio','.sp');
    assert.equal(e.mine('/api/produtos/trocar-tag').length,0,nome);
    assert.ok(e.document.querySelector('#p2-sair'),nome);
  }
  // A peça tirada continua fora (nada foi relido por cima).
  const e=await menusEditor(comPeca());
  e.document.querySelector('[data-p2-estrutura-del]').click();
  await e.abrir('categoria');await e.marcar('categoria','Celular');
  assert.equal(e.document.querySelectorAll('[data-p2-estrutura-linha]').length,0);
  // No modo Consulta a lixeira e o botão ficam desativados: clicar não suja nem muda nada.
  const c=await menusEditor(comPeca(),{consulta:{active:true}});
  c.document.querySelector('[data-p2-estrutura-del]').click();c.document.querySelector('[data-p2-estrutura-add]').click();
  assert.equal(mudouM362(c),false);
  assert.equal(c.document.querySelectorAll('[data-p2-estrutura-linha]').length,1);
});

test('M-73: Categoria de venda lists the active ones of the line department, asks before changing the line price and uses the Tabela column route',async()=>{
  let recusa=null;
  const e=await menusEditor(kitUranyx(),{patch:()=>recusa});
  const menu=await e.abrir('categoria_venda');
  // As opções vêm da linha relida agora no DaVinci (não da cópia do ERP).
  assert.equal(e.calls.at(-1).method,'GET');
  // M-143: em A–Z (antes, na ordem das colunas); o product_type de cada uma continua o mesmo.
  assert.deepEqual(e.opcoes('categoria_venda'),[['Acessórios',false],['Apple',false],['Diversos',false],['Regular',true],['Robusto',false]]);
  assert.equal(menu.querySelector('.p2-menu-nota').textContent,'Categorias de Contas Celular. Vale para a linha inteira da Tabela de Preços e muda o preço (pede confirmação).');
  await e.marcar('categoria_venda','Robusto');
  const janela=()=>e.document.getElementById('p2-confirmar');
  assert.ok(janela());assert.equal(janela().getAttribute('role'),'dialog');
  assert.equal(janela().querySelector('[data-p2-confirmar-texto]').textContent,'Isso muda a margem/frete da linha Uranyx F105 (dg019, dg020) na Tabela de Preços. Continuar?');
  // Cancelar não muda nada.
  janela().querySelector('[data-p2-confirmar="nao"]').click();await ticks();
  assert.equal(janela(),null);assert.equal(e.mine('/api/pricing/products/').length,0);
  await e.abrir('categoria_venda');await e.marcar('categoria_venda','Robusto');
  janela().querySelector('[data-p2-confirmar="sim"]').click();await ticks(10);
  const patch=e.mine('/api/pricing/products/');
  assert.equal(patch.length,1);assert.equal(patch[0].url,'/api/pricing/products/L19');assert.equal(patch[0].method,'PATCH');
  assert.deepEqual(patch[0].body,{product_type:4});assert.equal(patch[0].credentials,'same-origin');
  assert.equal(e.caixa('categoria_venda').textContent,'Robusto');
  assert.match(e.notice(),/Categoria de venda da linha Uranyx F105: Robusto\. Vale para todas as cores e tags da linha\./);
  // A rota recusa só com o código: a frase em português.
  recusa={status:400,body:{detail:{code:'invalid_segment'}}};
  await e.abrir('categoria_venda');await e.marcar('categoria_venda','Apple');janela().querySelector('[data-p2-confirmar="sim"]').click();await ticks(10);
  assert.equal(e.notice(),'Esta categoria de venda não existe mais neste departamento da Tabela de Preços.');
  assert.equal(e.caixa('categoria_venda').textContent,'Robusto');
  // Sem linha na Tabela de Preços: desde a M-143, liberada (a escolha fica no produto; testes da M-143).
  const s=await menusEditor(kitUranyx({price_table:null}),{rules:regrasUranyx({linha:null,centro_custo_herdado:{id:'CEL',nome:'Celular'},centro_custo_origem:'da categoria Celular Kit'})});
  // M-125: vazia, a dica (a nota do caso) ganha a frase do obrigatório.
  assert.equal(s.caixa('categoria_venda').disabled,false);assert.equal(s.caixa('categoria_venda').title,'Categorias de Contas Celular (pelo centro de custo Celular).\nObrigatório. Sem linha na Tabela de Preços, fica guardada no produto.');assert.equal(s.caixa('categoria_venda').textContent,'—');
  assert.match(s.caixa('centro_custo').title,/Em branco: usa Celular \(da categoria Celular Kit\)/);
  assert.equal(s.mine('/api/produto-regras/')[0].url,'/api/produto-regras/dg019.ra%2Ba020.ra?categoria=Celular+Kit');
  // Centro escolhido diferente do departamento da linha: travada (não muda o departamento da linha).
  const t=await menusEditor(kitUranyx(),{rules:regrasUranyx({centro_custo_id:'ELE',centro_custo:'Eletro'})});
  assert.equal(t.caixa('categoria_venda').disabled,true);assert.match(t.caixa('categoria_venda').title,/A linha da Tabela de Preços é do Celular/);
  t.caixa('categoria_venda').click();await ticks();assert.equal(t.document.querySelector('[data-p2-menu-box]'),null);
});

test('M-73: Tag de envio asks the M-46 preview, shows current → new code, swaps only after OK with an Idempotency-Key and reopens by the new code',async()=>{
  const simples=fullProduct({price_table:{line:'dg052,dg053',line_name:'uranyx A17',department:'Celular',pricing_id:'L53'}});
  const e=await menusEditor(simples,{consulta:{active:true},rules:regrasUranyx({sku:'dg053.sp',sku_base:'dg053'}),
    previa:b=>({body:{itens:[{sku:b.skus[0],novo:'dg053.ra',acao:'alterar',motivo:null}],alterar:1,pular:0}}),
    troca:b=>({body:{itens:[{sku:b.skus[0],novo:'dg053.ra',estado:'ok',motivo:null,situacao:'ok'}],ok:1,pulado:0,falhou:0,sem_confirmacao:0}})});
  assert.equal(e.caixa('tag_envio').textContent,'.sp');
  await e.abrir('tag_envio');
  assert.deepEqual(e.opcoes('tag_envio'),listasM73.tags_envio.map(t=>[t,t==='.sp']));
  await e.marcar('tag_envio','.ra');
  const previa=e.mine('/api/produtos/trocar-tag/previa');
  assert.equal(previa.length,1);assert.deepEqual(previa[0].body,{skus:['dg053.sp'],tag:'.ra'});assert.equal(previa[0].credentials,'same-origin');
  assert.equal(e.mine('/api/produtos/trocar-tag').filter(c=>c.path==='/api/produtos/trocar-tag').length,0,'nada trocado antes do OK');
  const janela=()=>e.document.getElementById('p2-tag-produto');
  assert.equal(janela().querySelector('[data-p2-tag-troca]').textContent,'dg053.sp → dg053.ra');
  // Cancelar: nada troca.
  janela().querySelector('[data-p2-tag-cancelar]').click();await ticks();
  assert.equal(janela(),null);assert.equal(e.calls.filter(c=>c.path==='/api/produtos/trocar-tag').length,0);
  await e.abrir('tag_envio');await e.marcar('tag_envio','.ra');
  janela().querySelector('[data-p2-tag-confirmar]').click();await ticks(12);
  const troca=e.calls.filter(c=>c.path==='/api/produtos/trocar-tag');
  assert.equal(troca.length,1);assert.deepEqual(troca[0].body,{skus:['dg053.sp'],tag:'.ra'});assert.match(troca[0].headers['Idempotency-Key'],/^[0-9a-f-]{36}$/);
  // Avisa e reabre pelo código novo.
  assert.equal(janela(),null);
  assert.equal(e.notice(),'O código mudou: dg053.sp → dg053.ra. O cadastro foi aberto pelo código novo.');
  assert.equal(e.document.querySelector('[data-campo=codigo] input').value,'dg053.ra');
  assert.equal(e.requests.length,0);
  // O ERP ainda sem o código novo: volta à lista e diz quando aparece.
  const l=await menusEditor(simples,{renomeia:false,rules:regrasUranyx({sku:'dg053.sp',sku_base:'dg053'}),
    previa:b=>({body:{itens:[{sku:b.skus[0],novo:'dg053.ci',acao:'alterar',motivo:null}],alterar:1,pular:0}}),
    troca:b=>({body:{itens:[{sku:b.skus[0],novo:'dg053.ci',estado:'ok',motivo:null,situacao:'ok'}],ok:1,pulado:0,falhou:0}})});
  await l.abrir('tag_envio');await l.marcar('tag_envio','.ci');
  l.document.getElementById('p2-tag-produto').querySelector('[data-p2-tag-confirmar]').click();await ticks(12);
  assert.equal(l.document.querySelector('#product-edit-form'),null);
  assert.equal(l.notice(),'O código mudou: dg053.sp → dg053.ci. A tela Estoque leva até ~1 hora para mostrar o código novo: abra o produto pela lista depois.');
});

test('M-73: Tag de envio follows the M-46 rules: a kit is skipped with its reason (no swap), and so is a code that already exists',async()=>{
  const e=await menusEditor(kitUranyx(),{
    previa:b=>({body:{itens:[{sku:b.skus[0],novo:'dg019.ra+a020.sp',acao:'pular',motivo:'kit não muda de tag: troque nas peças'}],alterar:0,pular:1}}),
    troca:()=>{throw new Error('não deveria trocar');}});
  const menu=await e.abrir('tag_envio');
  assert.match(menu.textContent,/Kit não troca de tag \(regra da troca de tag da Configuração\): troque nas peças/);
  await e.marcar('tag_envio','.sp');
  const janela=e.document.getElementById('p2-tag-produto');
  assert.equal(janela.querySelector('[data-p2-tag-troca]').textContent,'dg019.ra+a020.ra → dg019.ra+a020.sp');
  assert.equal(janela.querySelector('[data-p2-tag-motivo]').textContent,'Não troca: kit não muda de tag: troque nas peças');
  assert.equal(janela.querySelector('[data-p2-tag-confirmar]'),null);
  janela.querySelector('[data-p2-tag-cancelar]').click();await ticks();
  assert.equal(e.calls.filter(c=>c.path==='/api/produtos/trocar-tag').length,0);assert.equal(e.caixa('tag_envio').textContent,'.ra');
  // Código novo que já existe: o motivo da M-46, sem trocar.
  const x=await menusEditor(fullProduct(),{rules:regrasUranyx({sku:'dg053.sp',sku_base:'dg053'}),
    previa:b=>({body:{itens:[{sku:b.skus[0],novo:'dg053.ra',acao:'pular',motivo:'já existe: use Transferir no estoque'}],alterar:0,pular:1}})});
  await x.abrir('tag_envio');await x.marcar('tag_envio','.ra');
  assert.equal(x.document.querySelector('[data-p2-tag-motivo]').textContent,'Não troca: já existe: use Transferir no estoque');
  // O Bling fora do ar na prévia: a recusa como o DaVinci deu.
  const b=await menusEditor(fullProduct(),{rules:regrasUranyx({sku:'dg053.sp',sku_base:'dg053'}),previa:()=>({status:503,body:{detail:{code:'bling_not_connected',message:'Bling não conectado.'}}})});
  await b.abrir('tag_envio');await b.marcar('tag_envio','.ra');
  assert.equal(b.notice(),'Bling não conectado.');assert.equal(b.document.getElementById('p2-tag-produto'),null);
  // Na hora de trocar a M-46 ainda pode pular (outro trocou antes): mostra o motivo.
  const p=await menusEditor(fullProduct(),{rules:regrasUranyx({sku:'dg053.sp',sku_base:'dg053'}),
    previa:b=>({body:{itens:[{sku:b.skus[0],novo:'dg053.ra',acao:'alterar',motivo:null}],alterar:1,pular:0}}),
    troca:b=>({body:{itens:[{sku:b.skus[0],novo:'dg053.ra',estado:'pulado',motivo:'já existe: use Transferir no estoque',situacao:'pulado'}],ok:0,pulado:1,falhou:0}})});
  await p.abrir('tag_envio');await p.marcar('tag_envio','.ra');
  p.document.getElementById('p2-tag-produto').querySelector('[data-p2-tag-confirmar]').click();await ticks(12);
  assert.equal(p.document.querySelector('[data-p2-tag-motivo]').textContent,'Não trocou: já existe: use Transferir no estoque');
  assert.equal(p.document.querySelector('[data-campo=codigo] input').value,'dg053.sp');
});

test('M-73: whoever is not admin sees the four locked, and without the DaVinci they stay locked showing what the ERP knows',async()=>{
  const v=await menusEditor(kitUranyx(),{rules:regrasUranyx({pode_editar:false})});
  for(const campo of ['centro_custo','categoria','categoria_venda','tag_envio']){assert.equal(v.caixa(campo).disabled,true,campo);assert.match(v.caixa(campo).title,/Só o administrador altera\./,campo);}
  assert.deepEqual(['centro_custo','categoria','categoria_venda','tag_envio'].map(c=>v.caixa(c).textContent),['Celular','Celular Kit','Regular','.ra']);
  v.caixa('centro_custo').click();await ticks();
  assert.equal(v.document.querySelector('[data-p2-menu-box]'),null);assert.equal(v.mine('/api/centros-custo').length,0);
  // DaVinci sem resposta: travados, com a dica; a categoria e a tag (do ERP) continuam à mostra.
  const off=await menusEditor(kitUranyx(),{status:502});
  for(const campo of ['centro_custo','categoria','categoria_venda','tag_envio']){assert.equal(off.caixa(campo).disabled,true,campo);assert.match(off.caixa(campo).title,/Não consegui ler do DaVinci/,campo);}
  assert.deepEqual(['centro_custo','categoria','categoria_venda','tag_envio'].map(c=>off.caixa(c).textContent),['—','Celular Kit','—','.ra']);
  // Serviço: sem Categoria (como o select antigo de Características).
  const srv=await menusEditor(kitUranyx({sku:'srv.1',kind:'service'}));
  assert.equal(srv.cell('categoria').innerHTML,'');assert.ok(srv.caixa('centro_custo'));
});

// M-107…M-112 (27/11/2026): o cadastro do produto do Produtos 2 nos exemplos dos pedidos (dados de
// 27/11). Cores de mentira só aqui: nada vai a banco nenhum (o fetch é o do teste).
const dg115=(extra={})=>fullProduct({sku:'dg115.ci',name:'Uranyx A17 Pro Max 12.128 - Vermelho',cost_price:'630.0000',category:{version:1,id:'c3',path:[{name:'Celular'}]},price_table:null,...extra});
const regrasDg115=(extra={})=>({...regrasVazias,sku:'dg115.ci',sku_base:'dg115',centro_custo_id:null,centro_custo:null,centro_custo_herdado:{id:'CEL',nome:'Celular'},centro_custo_origem:'da categoria Celular',linha:null,cor_id:null,cor:null,...extra});
const coresM107=[{id:'C-AZ',nome:'Azul'},{id:'C-VE',nome:'Vermelho'}];
const pecaM111=(sku,name,available,cost)=>({sku,name,kind:'simple',components:[],balances:[{depot:'geral',physical:String(available),reserved:'0',available:String(available)}],price:'1.0000',cost_price:cost,details:{version:1,status:'active'}});
const pecas054=()=>[pecaM111('dg054.sp','Uranyx A17 Pro Max 12.128 - Branco',193,'630.0000'),pecaM111('a004.sp','Relógio Uranyx USW10',116,'65.0000'),pecaM111('a019.sp','Uranyx Tag IOS/Android UAT001',98,'22.0000')];
// O kit do pedido M-111; a composição guardada fora da ordem do código, para conferir a ordem da tabela.
const kit054=(extra={})=>fullProduct({sku:'dg054.sp+a004.sp+a019.sp',name:'Uranyx A17 Branco + Relógio + Tag',kind:'kit',cost_price:'717.0000',price_table:null,components:[{sku:'a019.sp',quantity:'1.000'},{sku:'dg054.sp',quantity:'1.000'},{sku:'a004.sp',quantity:'1.000'}],structure:{version:3,mode:'virtual',components:[{sku:'a019.sp',quantity:'1.000'},{sku:'dg054.sp',quantity:'1.000'},{sku:'a004.sp',quantity:'1.000'}],expanded:[]},...extra});
const regrasKit054=(extra={})=>regrasDg115({sku:'dg054.sp+a004.sp+a019.sp',sku_base:'dg054+a004+a019',...extra});
const linha1=d=>[...d.querySelectorAll('.product-group[data-grupo=descricao]>.product-group-cells>[data-campo]')].map(c=>c.dataset.campo);

test('M-107: Cor comes right before Formato in row 1 — a menu box without the arrow, only the colours of Cadastros › Produtos, read each time it opens',async()=>{
  const e=await menusEditor(dg115(),{rules:regrasDg115()});
  assert.deepEqual(linha1(e.document),['nome','composicao','produto_modelo','produto_modelo_fabricante','cor','formato','codigo','situacao']);
  const cell=e.cell('cor');assert.ok(cell.classList.contains('product-head-cell'));
  assert.equal(cell.querySelector('label.p2-menu-cell').firstChild.textContent,'Cor');
  const box=e.caixa('cor');
  assert.ok(box.classList.contains('p2-menu-caixa'));assert.equal(box.type,'button');assert.equal(box.name,'');
  assert.equal(box.querySelector('svg'),null,'sem a seta');
  assert.equal(box.title,'Só as cores cadastradas em Cadastros › Produtos cor.');
  // Sem cor: "—" em cinza. Nada vem do nome ("… - Vermelho").
  assert.equal(box.textContent,'—');assert.ok(box.classList.contains('is-vazio'));
  // As outras caixas de menu continuam com a seta.
  for(const c of ['centro_custo','categoria','categoria_venda','tag_envio'])assert.ok(e.caixa(c).querySelector('svg.p2-menu-seta'),c);
  // A lista começa vazia.
  let menu=await e.abrir('cor');
  assert.ok(menu.classList.contains('p2-menu'));assert.equal(menu.textContent,'Nenhuma cor cadastrada.');
  const lidas=e.mine('/api/produto-cadastros/cores');
  assert.equal(lidas.length,1);assert.equal(lidas[0].method,'GET');assert.equal(lidas[0].credentials,'same-origin');
  e.caixa('cor').click();await ticks();assert.equal(e.document.querySelector('[data-p2-menu-box]'),null);
  // Lida de novo a cada abertura: a cor cadastrada agora já aparece, na ordem do DaVinci (alfabética).
  e.box.cores=coresM107;
  menu=await e.abrir('cor');
  assert.equal(e.mine('/api/produto-cadastros/cores').length,2);
  assert.deepEqual(e.opcoes('cor'),[['Azul',false],['Vermelho',false]]);
  assert.equal(menu.querySelectorAll('label.p2-menu-linha>input[type=checkbox]').length,2);
  assert.equal(menu.querySelector('input:not([type=checkbox]),textarea'),null,'sem texto livre');
  assert.equal(e.requests.length,0);
});

test('M-107: one colour per product, saved at once in the DaVinci (also in modo Consulta); unchecking leaves no colour; a refusal puts the box back and shows the error',async()=>{
  const e=await menusEditor(dg115(),{rules:regrasDg115(),cores:coresM107,consulta:{active:true}});
  assert.ok(e.document.querySelector('#product-edit-form.read-only'));assert.equal(e.caixa('cor').disabled,false);
  const puts=()=>e.calls.filter(c=>c.method==='PUT');
  await e.abrir('cor');await e.marcar('cor','Vermelho');
  assert.equal(puts().length,1);
  assert.deepEqual([puts()[0].path,puts()[0].body,puts()[0].credentials],['/api/produto-regras/dg115.ci',{cor_id:'C-VE'},'same-origin']);
  assert.equal(e.caixa('cor').textContent,'Vermelho');assert.ok(!e.caixa('cor').classList.contains('is-vazio'));
  assert.equal(e.document.querySelector('[data-p2-menu-box]'),null,'o menu fecha depois de gravar');
  assert.match(e.notice(),/Cor de dg115: Vermelho/);
  // Marcar outra troca (uma cor por produto).
  await e.abrir('cor');assert.deepEqual(e.opcoes('cor'),[['Azul',false],['Vermelho',true]]);
  await e.marcar('cor','Azul');assert.deepEqual(puts().at(-1).body,{cor_id:'C-AZ'});assert.equal(e.caixa('cor').textContent,'Azul');
  // Desmarcar a marcada: o produto fica sem cor.
  await e.abrir('cor');await e.marcar('cor','Azul');
  assert.deepEqual(puts().at(-1).body,{cor_id:null});assert.equal(e.caixa('cor').textContent,'—');assert.ok(e.caixa('cor').classList.contains('is-vazio'));
  assert.match(e.notice(),/dg115 ficou sem cor/);
  // O DaVinci recusa (a cor saiu de Cadastros): a caixa volta ao que era e a tela mostra o erro.
  await e.abrir('cor');await e.marcar('cor','Azul');
  e.box.corRecusa={status:400,body:{detail:{code:'cor_invalida',message:'Cor não encontrada: ela pode ter sido excluída em Cadastros › Produtos cor. Feche e abra o produto de novo.'}}};
  await e.abrir('cor');await e.marcar('cor','Vermelho');
  assert.equal(e.caixa('cor').textContent,'Azul');assert.equal(e.document.querySelector('[data-p2-menu-box]'),null);
  assert.equal(e.notice(),'Cor não encontrada: ela pode ter sido excluída em Cadastros › Produtos cor. Feche e abra o produto de novo.');
  assert.ok(e.document.getElementById('notice').classList.contains('error'));
  // Nada passou pelo ERP (o modo Consulta trava o cadastro, não a Cor) nem deixou o cadastro "sujo".
  assert.equal(e.requests.length,0);assert.equal(mudouM362(e),false);
});

test('M-107: dg115.sp reads the colour dg115.ci saved (the code without the tag), a kit keeps its own; who is not admin sees it locked; Salvar produto never sends it',async()=>{
  // O DaVinci guarda pela base (dg115): o dg115.sp pede o dele e recebe a mesma cor.
  const sp=await menusEditor(dg115({sku:'dg115.sp'}),{rules:regrasDg115({sku:'dg115.sp',cor_id:'C-VE',cor:'Vermelho'}),cores:coresM107});
  assert.equal(sp.mine('/api/produto-regras/')[0].path,'/api/produto-regras/dg115.sp');
  assert.equal(sp.caixa('cor').textContent,'Vermelho');
  await sp.abrir('cor');assert.deepEqual(sp.opcoes('cor'),[['Azul',false],['Vermelho',true]]);
  sp.caixa('cor').click();await ticks();
  fecharCadastro(sp.document,{mexe:true});await ticks();
  assert.deepEqual(sp.requests.map(r=>r.kind),['product.update']);
  for(const k of ['cor','cor_id'])assert.equal(k in sp.requests[0].payload.data,false,k);
  // O kit grava pelo código dele (o DaVinci guarda em dg115+a001).
  const k=await menusEditor(dg115({sku:'dg115.ci+a001.ci',kind:'kit',structure:{version:1,mode:'virtual',components:[{sku:'dg115.ci',quantity:'1'}],expanded:[]}}),{rules:regrasDg115({sku:'dg115.ci+a001.ci',sku_base:'dg115+a001'}),cores:coresM107});
  await k.abrir('cor');await k.marcar('cor','Vermelho');
  assert.equal(k.calls.filter(c=>c.method==='PUT')[0].path,'/api/produto-regras/dg115.ci%2Ba001.ci');assert.match(k.notice(),/Cor de dg115\+a001: Vermelho/);
  // Quem não é administrador vê a cor, travada.
  const v=await menusEditor(dg115(),{rules:regrasDg115({pode_editar:false,cor_id:'C-VE',cor:'Vermelho'}),cores:coresM107});
  assert.equal(v.caixa('cor').textContent,'Vermelho');assert.equal(v.caixa('cor').disabled,true);assert.match(v.caixa('cor').title,/Só o administrador altera\./);
  v.caixa('cor').click();await ticks();assert.equal(v.mine('/api/produto-cadastros/cores').length,0);
  // DaVinci sem resposta: travada, "—", com a dica.
  const off=await menusEditor(dg115(),{status:502});
  assert.equal(off.caixa('cor').disabled,true);assert.equal(off.caixa('cor').textContent,'—');assert.match(off.caixa('cor').title,/Não consegui ler do DaVinci/);
});

test('M-108: Formato right before Código (SKU) only informs — Simples or Composto checked, boxes disabled, in modo Consulta, outside it and without the DaVinci',async()=>{
  for(const consulta of [{active:true},undefined]){
    const s=await menusEditor(dg115(),{rules:regrasDg115(),consulta});
    const row=linha1(s.document);
    assert.deepEqual(row.slice(row.indexOf('cor'),row.indexOf('cor')+4),['cor','formato','codigo','situacao']);
    assert.equal(s.cell('formato').querySelector('label.p2-menu-cell').firstChild.textContent,'Formato');
    const box=s.caixa('formato');
    assert.equal(box.textContent,'Simples');assert.equal(box.querySelector('svg'),null,'sem a seta');assert.equal(box.disabled,false);
    assert.equal(box.title,'Informa se o produto é simples ou composto (kit).');
    const menu=await s.abrir('formato');
    assert.deepEqual(s.opcoes('formato'),[['Simples',true],['Composto',false]]);
    for(const i of menu.querySelectorAll('input[type=checkbox]'))assert.equal(i.disabled,true);
    // Clicar na outra não muda nada e não grava nada.
    const outra=menu.querySelectorAll('[data-p2-menu-opcao]')[1];
    outra.click();outra.closest('label').click();outra.dispatchEvent(new s.w.MouseEvent('click',{bubbles:true,cancelable:true}));await ticks();
    assert.deepEqual(s.opcoes('formato'),[['Simples',true],['Composto',false]]);
    assert.equal(s.caixa('formato').textContent,'Simples');
    assert.equal(s.calls.filter(c=>c.method!=='GET').length,0);assert.equal(s.requests.length,0);
  }
  // O kit do pedido: Composto.
  const k=await menusEditor(kit054(),{rules:regrasKit054(),others:pecas054()});
  assert.equal(k.caixa('formato').textContent,'Composto');
  await k.abrir('formato');assert.deepEqual(k.opcoes('formato'),[['Simples',false],['Composto',true]]);
  // Serviço é Simples; sem o DaVinci o Formato continua abrindo (não depende dele).
  const off=await menusEditor(dg115({kind:'service'}),{status:502});
  assert.equal(off.caixa('formato').textContent,'Simples');assert.equal(off.caixa('formato').disabled,false);
  await off.abrir('formato');assert.deepEqual(off.opcoes('formato'),[['Simples',true],['Composto',false]]);
});

test('M-109: Custo (R$) right after the Condição (M-122) shows cost_price with comma and two places, only read in modo Consulta; the Estoque tab is gone and its fields are never sent',async()=>{
  const open=async(product,over={})=>{const ctx=await setup({products:[product],...over});ctx.dom.window.HTMLElement.prototype.scrollIntoView=()=>{};ctx.document.querySelector('nav [data-page=products]').click();ctx.document.querySelector(`[data-edit-product="${product.sku}"]`).click();return ctx;};
  const {dom,document:d,requests}=await open(dg115());
  const venda=[...d.querySelectorAll('.product-group[data-grupo=venda] [data-campo]')].map(c=>c.dataset.campo),at=venda.indexOf('condicao');
  assert.deepEqual(venda.slice(at,at+3),['condicao','custo','condicao_especial']);
  const cell=d.querySelector('[data-campo=custo]');assert.ok(cell.classList.contains('product-head-cell'));
  assert.equal(cell.querySelector('label').firstChild.textContent,'Custo (R$) *');
  const custo=()=>d.querySelector('[data-campo=custo] input');
  assert.equal(custo().value,'630,00');assert.equal(custo().readOnly,false);
  // A aba Estoque saiu inteira (o custo veio para cá).
  assert.equal(d.querySelector('[data-product-edit-tab=stock]'),null);assert.equal(d.querySelector('[data-product-section=stock]'),null);
  assert.doesNotMatch(d.querySelector('#product-edit-form').textContent,/Preço de custo do cadastro|Controle de Estoques|Crossdocking|Mínimo|Máximo|Localização|custo médio físico/);
  // Salvar sem mexer: o custo não vai (o servidor mantém as quatro casas), nem Mínimo, Máximo, Crossdocking e Localização.
  const submit=async()=>{fecharCadastro(d);await ticks();};
  d.querySelector('#product-edit-form [name=name]').value='Outro nome';
  await submit();
  assert.deepEqual(requests.map(r=>r.kind),['product.update']);
  for(const k of ['cost_price','stock_min','stock_max','crossdocking','location'])assert.equal(k in requests[0].payload.data,false,k);
  // Mexido, vai o número digitado (a vírgula vira ponto); inválido nem vai.
  const abre=()=>{requests.length=0;d.querySelector('[data-edit-product]').click();};
  abre();custo().value='631,5';await submit();assert.equal(requests[0].payload.data.cost_price,'631.5');
  abre();custo().value='1.234,56';await submit();assert.equal(requests[0].payload.data.cost_price,'1234.56');
  abre();custo().value='abc';await submit();assert.equal(requests.length,0);assert.equal(d.getElementById('product-edit-aviso').textContent,'Custo (R$) inválido: use um número, ex.: 630,00. Nada foi salvo.');
  // Zero aparece 0,00; sem custo, vazio; o produto composto mostra o custo do próprio produto.
  assert.equal((await open(dg115({cost_price:'0.0000'}))).document.querySelector('[data-campo=custo] input').value,'0,00');
  assert.equal((await open(dg115({cost_price:null}))).document.querySelector('[data-campo=custo] input').value,'');
  assert.equal((await open(kit054())).document.querySelector('[data-campo=custo] input').value,'717,00');
  // Modo Consulta: só leitura.
  const ro=await open(dg115(),{consulta:{active:true}});
  assert.equal(ro.document.querySelector('#product-edit-form.read-only [data-campo=custo] input').readOnly,true);
});

// M-122 (28/11/2026): a Condição do produto (o tipo "Condição" de Cadastros › Produtos: Avulso, Novo,
// Salvado), no grupo VENDA no lugar da Margem mín (%). Condições de mentira só aqui (o fetch é o do teste).
const condicoesM122=[{id:'K-AV',nome:'Avulso'},{id:'K-NO',nome:'Novo'},{id:'K-SA',nome:'Salvado'}];
// M-201: a nota perdeu o "Pode marcar mais de uma." (a Condição tem um valor só).
const notaM122='Só as condições cadastradas em Cadastros › Produtos condições.';
const z0400Regras=(extra={})=>regrasDg115({sku:'z0400',sku_base:'z0400',...extra});
const z0400Produto=(extra={})=>dg115({sku:'z0400',name:'Uranyx C68 Plus 24.512 - Azul AVULSO SALVADO',...extra});
test('M-122: Condição sits in VENDA where the Margem mín was (between Tag de envio and Custo) — the Cor box without arrow and a 280px menu with the Condição names of Cadastros › Produtos A–Z, read each time it opens',async()=>{
  const e=await menusEditor(z0400Produto(),{rules:z0400Regras()});
  const venda=[...e.document.querySelectorAll('.product-group[data-grupo=venda] [data-campo]')].map(c=>c.dataset.campo);
  assert.deepEqual(venda,['centro_custo','categoria','categoria_venda','condicao','custo','condicao_especial','ncm','duimp_padrao']);
  assert.equal(e.cell('margem_min'),null,'a Margem mín (%) saiu');
  const cell=e.cell('condicao');assert.ok(cell.classList.contains('product-head-cell'));
  assert.equal(cell.querySelector('label.p2-menu-cell').firstChild.textContent,'Condição');
  assert.doesNotMatch(cell.textContent,/\*/,'opcional: sem asterisco');
  const box=e.caixa('condicao');
  assert.ok(box.classList.contains('p2-menu-caixa'));assert.equal(box.type,'button');assert.equal(box.name,'');
  assert.equal(box.querySelector('svg'),null,'sem a seta, como a Cor');assert.equal(box.title,notaM122);
  // Nasce vazia (nada vem do nome "… AVULSO SALVADO"): "—" em cinza, como a Cor vazia.
  assert.equal(box.textContent,'—');assert.ok(box.classList.contains('is-vazio'));
  // Lista vazia em Cadastros › Produtos.
  let menu=await e.abrir('condicao');
  assert.ok(menu.classList.contains('p2-menu'));assert.equal(menu.dataset.p2MenuBox,'condicao');
  assert.deepEqual([...menu.querySelectorAll('.p2-menu-nota')].map(p=>p.textContent),[notaM122,'Nenhuma condição cadastrada.']);
  const lidas=()=>e.mine('/api/produto-cadastros/condicoes');
  assert.equal(lidas().length,1);assert.equal(lidas()[0].method,'GET');assert.equal(lidas()[0].credentials,'same-origin');
  e.caixa('condicao').click();await ticks();assert.equal(e.document.querySelector('[data-p2-menu-box]'),null);
  // Lida de novo a cada abertura, na ordem do DaVinci (A–Z), com a nota no alto e uma caixinha por condição.
  e.box.condicoes=condicoesM122;
  menu=await e.abrir('condicao');
  assert.equal(lidas().length,2);
  assert.equal(menu.firstElementChild.textContent,notaM122);
  assert.deepEqual(e.opcoes('condicao'),[['Avulso',false],['Novo',false],['Salvado',false]]);
  assert.equal(menu.querySelectorAll('label.p2-menu-linha>input[type=checkbox]').length,3);
  assert.equal(menu.querySelector('input:not([type=checkbox]),textarea,select'),null,'sem texto livre');
  // O menu com 280px de largura (o CSS de verdade).
  withRealCss(e.document);assert.equal(e.w.getComputedStyle(menu).width,'280px');
  // Não é o "condition" do Bling (novo/usado): ele não vira caixa nem campo da tela.
  assert.equal(e.document.querySelector('#product-edit-form [name=condition]'),null);
  assert.equal(e.requests.length,0);assert.equal(e.calls.filter(c=>c.method!=='GET').length,0);
});

test('M-201: z0400 — the Condição is a single choice like the Cor: another one swaps, unmarking leaves it empty, saves at once (also in modo Consulta) and closes; the menu in the standard (12px, 16px blue box), A–Z; a refusal puts it back',async()=>{
  // As opções chegam fora de ordem: a tela mostra em A–Z.
  const e=await menusEditor(z0400Produto(),{rules:z0400Regras(),condicoes:[condicoesM122[2],condicoesM122[0],condicoesM122[1]],consulta:{active:true}});
  assert.ok(e.document.querySelector('#product-edit-form.read-only'));assert.equal(e.caixa('condicao').disabled,false);
  const puts=()=>e.calls.filter(c=>c.method==='PUT'),aberto=()=>e.cell('condicao').querySelector('[data-p2-menu-box=condicao]');
  let menu=await e.abrir('condicao');
  assert.deepEqual(e.opcoes('condicao'),[['Avulso',false],['Novo',false],['Salvado',false]],'A–Z');
  assert.equal(menu.firstElementChild.textContent,notaM122);assert.doesNotMatch(menu.textContent,/Pode marcar mais de uma/);
  // O menu no padrão: opções com 12px e a caixinha de 16px azul (o CSS de verdade).
  withRealCss(e.document);
  const linha=menu.querySelector('label.p2-menu-linha'),caixinha=linha.querySelector('input[type=checkbox]'),css=e.w.getComputedStyle(linha),cx=e.w.getComputedStyle(caixinha);
  // A cor é a --tema-caixa da tela (no Azul, #285be7, o --accent; a mesma das caixinhas dos outros menus).
  assert.equal(css.fontSize,'12px');assert.equal(cx.width,'16px');assert.equal(cx.height,'16px');assert.equal(cx.accentColor,'var(--tema-caixa)');
  // Linhas de 24px como as dos outros menus (4px + 16px + 4px; revisão de 30/11: eram 5px + 16px + 5px = 26px).
  assert.deepEqual([css.paddingTop,css.lineHeight,css.paddingBottom],['4px','16px','4px']);
  assert.equal(e.w.getComputedStyle(e.document.documentElement).getPropertyValue('--accent').trim(),'#285be7');
  assert.equal(e.w.getComputedStyle(e.document.documentElement).getPropertyValue('--tema-caixa').trim(),'#285be7');
  // Marca Salvado: grava na hora (a lista com ela) e fecha, como a Cor.
  await e.marcar('condicao','Salvado');
  assert.deepEqual([puts()[0].path,puts()[0].body,puts()[0].credentials],['/api/produto-regras/z0400',{condicao_ids:['K-SA']},'same-origin']);
  assert.equal(aberto(),null,'fecha, como a Cor');
  assert.equal(e.caixa('condicao').textContent,'Salvado');assert.ok(!e.caixa('condicao').classList.contains('is-vazio'));
  assert.match(e.notice(),/Condição de z0400: Salvado\./);
  // Marcar outra TROCA (não soma).
  await e.abrir('condicao');assert.deepEqual(e.opcoes('condicao'),[['Avulso',false],['Novo',false],['Salvado',true]]);
  // Enquanto grava, a caixa já mostra a escolhida e o menu espera.
  let solta;e.box.segurar=new Promise(r=>{solta=r;});
  const novo=[...aberto().querySelectorAll('[data-p2-menu-opcao]')].find(i=>i.closest('label').textContent==='Novo');novo.click();await ticks();
  assert.equal(e.caixa('condicao').textContent,'Novo');
  assert.ok([...aberto().querySelectorAll('input[type=checkbox]')].every(i=>i.disabled));assert.match(aberto().textContent,/Gravando…/);
  e.box.segurar=null;solta();await ticks(10);
  assert.deepEqual(puts().at(-1).body,{condicao_ids:['K-NO']});
  assert.equal(aberto(),null);assert.equal(e.caixa('condicao').textContent,'Novo');assert.match(e.notice(),/Condição de z0400: Novo\./);
  // Desmarcar a marcada deixa vazio ("—").
  await e.abrir('condicao');await e.marcar('condicao','Novo');
  assert.deepEqual(puts().at(-1).body,{condicao_desmarcar:'K-NO'});
  assert.equal(e.caixa('condicao').textContent,'—');assert.ok(e.caixa('condicao').classList.contains('is-vazio'));assert.match(e.notice(),/z0400 ficou sem condição/);
  // O DaVinci recusa: a caixa volta ao que era e a tela mostra o motivo.
  await e.abrir('condicao');await e.marcar('condicao','Avulso');
  assert.equal(e.caixa('condicao').textContent,'Avulso');
  const recusa='Escolha uma condição só.';
  e.box.condicaoRecusa={status:400,body:{detail:{code:'condicao_uma_so',message:recusa}}};
  await e.abrir('condicao');await e.marcar('condicao','Salvado');
  assert.equal(aberto(),null);assert.equal(e.caixa('condicao').textContent,'Avulso','falhou: volta ao que era');
  assert.equal(e.notice(),recusa);assert.ok(e.document.getElementById('notice').classList.contains('error'));
  // Só a Condição foi ao DaVinci (uma escolha por vez): nada da Margem mín, da Cor nem do condition do Bling.
  assert.ok(puts().every(c=>Object.keys(c.body).length===1&&(c.body.condicao_ids?.length===1||'condicao_desmarcar' in c.body)));
  // Nada passou pelo ERP (o modo Consulta trava o cadastro, não a Condição) nem deixou o cadastro "sujo".
  assert.equal(e.requests.length,0);assert.equal(mudouM362(e),false);
});

test('M-201: a product that still has two conditions (from before) shows both; unmarking one keeps the other; choosing another swaps both',async()=>{
  const regras=()=>z0400Regras({condicao_ids:['K-AV','K-SA'],condicao_nomes:['Avulso','Salvado']});
  const e=await menusEditor(z0400Produto(),{rules:regras(),condicoes:condicoesM122});
  const puts=()=>e.calls.filter(c=>c.method==='PUT');
  assert.equal(e.caixa('condicao').textContent,'Avulso, Salvado');
  await e.abrir('condicao');assert.deepEqual(e.opcoes('condicao'),[['Avulso',true],['Novo',false],['Salvado',true]]);
  await e.marcar('condicao','Avulso');
  assert.deepEqual(puts().at(-1).body,{condicao_desmarcar:'K-AV'});
  assert.equal(e.caixa('condicao').textContent,'Salvado');assert.match(e.notice(),/Condição de z0400: Salvado\./);
  const t=await menusEditor(z0400Produto(),{rules:regras(),condicoes:condicoesM122});
  await t.abrir('condicao');await t.marcar('condicao','Novo');
  assert.deepEqual(t.calls.filter(c=>c.method==='PUT').at(-1).body,{condicao_ids:['K-NO']});
  assert.equal(t.caixa('condicao').textContent,'Novo');
});

test('M-122: the condition is by the code without the tag, a kit keeps its own; who is not admin sees it locked; without the DaVinci locked "—"; Salvar produto never sends it and the Bling condition goes back as loaded',async()=>{
  // O DaVinci guarda pela base (dg115): o dg115.sp pede o dele e recebe as mesmas condições, em A–Z.
  const sp=await menusEditor(dg115({sku:'dg115.sp'}),{rules:regrasDg115({sku:'dg115.sp',condicao_ids:['K-AV','K-SA'],condicao_nomes:['Avulso','Salvado']}),condicoes:condicoesM122});
  assert.equal(sp.mine('/api/produto-regras/')[0].path,'/api/produto-regras/dg115.sp');
  assert.equal(sp.caixa('condicao').textContent,'Avulso, Salvado');
  await sp.abrir('condicao');assert.deepEqual(sp.opcoes('condicao'),[['Avulso',true],['Novo',false],['Salvado',true]]);
  sp.caixa('condicao').click();await ticks();
  fecharCadastro(sp.document,{mexe:true});await ticks();
  assert.deepEqual(sp.requests.map(r=>r.kind),['product.update']);
  for(const k of ['condicao','condicao_ids','condicao_nomes','condicao_marcar','margem_min'])assert.equal(k in sp.requests[0].payload.data,false,k);
  assert.equal(sp.requests[0].payload.data.condition,'new','o condition do Bling volta como foi carregado');
  // O kit marca pelo código dele (o DaVinci guarda em dg115+a001).
  const k=await menusEditor(dg115({sku:'dg115.ci+a001.ci',kind:'kit',structure:{version:1,mode:'virtual',components:[{sku:'dg115.ci',quantity:'1'}],expanded:[]}}),{rules:regrasDg115({sku:'dg115.ci+a001.ci',sku_base:'dg115+a001'}),condicoes:condicoesM122});
  await k.abrir('condicao');await k.marcar('condicao','Novo');
  assert.deepEqual(k.calls.filter(c=>c.method==='PUT')[0].body,{condicao_ids:['K-NO']},'M-201: a escolha vai como a lista com ela');
  assert.equal(k.calls.filter(c=>c.method==='PUT')[0].path,'/api/produto-regras/dg115.ci%2Ba001.ci');assert.match(k.notice(),/Condição de dg115\+a001: Novo\./);
  // Quem não é administrador vê as condições, travadas (nem abre o menu).
  const v=await menusEditor(dg115(),{rules:regrasDg115({pode_editar:false,condicao_ids:['K-NO'],condicao_nomes:['Novo']}),condicoes:condicoesM122});
  assert.equal(v.caixa('condicao').textContent,'Novo');assert.equal(v.caixa('condicao').disabled,true);assert.match(v.caixa('condicao').title,/Só o administrador altera\./);
  v.caixa('condicao').click();await ticks();assert.equal(v.mine('/api/produto-cadastros/condicoes').length,0);
  // DaVinci sem resposta: travada, "—", com a dica.
  const off=await menusEditor(dg115(),{status:502});
  assert.equal(off.caixa('condicao').disabled,true);assert.equal(off.caixa('condicao').textContent,'—');assert.match(off.caixa('condicao').title,/Não consegui ler do DaVinci/);
});

test('M-110/M-121: the product screen has no right panel and no Histórico do cadastro; M-362: in both modes no strip and no save button, only the Fechar top right, in place of Atualizar',async()=>{
  for(const consulta of [{active:true},{active:false}]){
    const {dom,document:d}=await setup({products:[fullProduct()],consulta});dom.window.HTMLElement.prototype.scrollIntoView=()=>{};
    d.querySelector('nav [data-page=products]').click();d.querySelector('[data-edit-product]').click();
    const form=d.querySelector('#product-edit-form'),actions=d.querySelector('header .header-actions');
    assert.equal(d.body.dataset.productEditor,'true');assert.equal(d.getElementById('action-rail').innerHTML,'');
    assert.doesNotMatch(d.querySelector('main').textContent,/Pedidos registrados preservam o cadastro e a composição usados na venda|Cadastro do produto/);
    assert.equal(form.querySelector('[data-product-details-history]'),null);
    // M-121: o Atualizar não é apagado (os "Atualizar listagem" das outras telas clicam nele); quem o
    // esconde com o cadastro aberto é o CSS (teste M-121 abaixo, com o CSS de verdade).
    assert.ok(actions.querySelector('#refresh'));
    // M-121: a frase "Somente consulta…" saiu do cadastro.
    assert.doesNotMatch(d.querySelector('main').textContent,/Somente consulta/);assert.equal(d.querySelector('.consulta-note'),null);
    // Sem frase e sem botões, a faixa não existe: o Nome começa logo abaixo da linha do nome do produto.
    assert.equal(form.querySelector('.form-footer'),null);assert.ok(form.firstElementChild.classList.contains('product-head'));
    assert.equal(form.querySelector('#product-edit-cancel'),null);
    // O Fechar no canto superior direito: o último da linha do título, no lugar do Atualizar.
    const fechar=actions.querySelector('#product-edit-cancel');
    assert.equal(fechar.textContent,'Fechar');assert.equal(fechar.type,'button');assert.ok(fechar.classList.contains('secondary'));
    assert.equal(actions.lastElementChild,fechar);assert.equal(d.querySelector('header').lastElementChild,actions);
    assert.equal(d.querySelectorAll('#product-edit-cancel').length,1);
    assert.equal(form.querySelectorAll('button[type=submit],button:not([type])').length,0,'sem Salvar');
    assert.doesNotMatch(d.body.textContent,/Salvar produto|Salvar alterações do produto/);
    // Ao fechar, a lista volta sem nenhum Fechar no alto, e as outras telas voltam com o painel.
    d.querySelector('#product-edit-cancel').click();
    assert.equal(d.body.dataset.productEditor,'false');assert.equal(d.querySelector('#product-edit-form'),null);
    assert.equal(d.querySelector('#product-edit-cancel'),null);assert.deepEqual([...actions.children].map(b=>b.id),['back','refresh']);
    d.querySelector('nav [data-page=stock]').click();assert.notEqual(d.getElementById('action-rail').innerHTML,'');
    assert.equal(d.querySelector('#product-edit-cancel'),null);
    // M-176 (29/11/2026): o Pedidos 2 (modo consulta) também sem o painel; fora dele, os Pedidos próprios o mantêm.
    d.querySelector('nav [data-page=orders]').click();
    if(consulta.active)assert.equal(d.getElementById('action-rail').innerHTML,'');else assert.notEqual(d.getElementById('action-rail').innerHTML,'');
  }
});

// M-121 (28/11/2026): o exemplo do pedido (z0400), com o CSS de verdade (style.css + bling-layout.css) no
// jsdom: o que aparece, onde e com que medidas.
const withRealCss=d=>{const st=d.createElement('style');st.textContent=['style.css','bling-layout.css'].map(f=>fs.readFileSync(path.join(assets,f),'utf8')).join('\n');d.head.append(st);};
const z0400=()=>fullProduct({sku:'z0400',name:'Uranyx C68 Plus 24.512 - Azul AVULSO SALVADO'});
test('M-121: z0400 in Produtos 2 (modo Consulta) — on the product line only the Fechar, top right as a bar button; no Atualizar, no phrase, no MARKETING; fields stay locked; closing does what it always did',async()=>{
  const consulta={active:true,reason:'automático',message:'Modo consulta.',read_posts:[]};
  const {dom,document:d}=await setup({products:[z0400(),fullProduct()],consulta},'http://127.0.0.1:8765/erp?embed=1#products');
  dom.window.HTMLElement.prototype.scrollIntoView=()=>{};withRealCss(d);
  const css=el=>dom.window.getComputedStyle(el),shown=el=>!!el&&css(el).display!=='none';
  const visible=()=>[...d.querySelectorAll('header .header-actions>*')].filter(shown).map(b=>b.textContent.trim());
  // Hoje, na lista (aba Produtos), o Atualizar do canto já não aparece (o da barra fica); nada de Fechar.
  const search=d.querySelector('#catalog-search [name=query]');search.value='z0400';search.form.dispatchEvent(new dom.window.Event('submit',{bubbles:true,cancelable:true}));
  assert.deepEqual(visible(),[]);
  d.querySelector('[data-edit-product="z0400"]').click();
  assert.equal(d.querySelector('header h1').textContent,'Uranyx C68 Plus 24.512 - Azul AVULSO SALVADO');
  // Na linha do nome do produto, só o Fechar, alinhado à margem direita (o header com 14px à direita, como o conteúdo).
  assert.deepEqual(visible(),['Fechar']);
  assert.equal(css(d.getElementById('refresh')).display,'none');assert.ok(d.getElementById('refresh'),'o botão continua na página');
  assert.equal(css(d.querySelector('header')).paddingRight,'14px');assert.equal(css(d.getElementById('content')).paddingRight,'14px');
  const f=css(d.querySelector('header #product-edit-cancel'));
  assert.deepEqual([f.fontSize,f.fontWeight,f.height,f.borderRadius,f.backgroundColor,f.color,f.borderTopWidth,f.borderTopStyle,f.borderTopColor],['12px','500','28px','8px','rgb(255, 255, 255)','rgb(15, 23, 41)','1px','solid','rgb(229, 231, 235)']);
  assert.match(f.fontFamily,/^ui-sans-serif/);
  // As mesmas medidas do Atualizar do Produtos 2 (o botão de barra que o ERP já tinha).
  d.body.dataset.productEditor='false';d.body.dataset.productsTab='listings';
  const a=css(d.getElementById('refresh'));
  assert.deepEqual([a.fontSize,a.fontWeight,a.height,a.borderRadius,a.backgroundColor,a.color,a.borderTopWidth,a.borderTopColor],[f.fontSize,f.fontWeight,f.height,f.borderRadius,f.backgroundColor,f.color,f.borderTopWidth,f.borderTopColor]);
  d.body.dataset.productEditor='true';d.body.dataset.productsTab='';
  // Sem a frase e sem a faixa: o Nome logo abaixo da linha do nome.
  const form=d.querySelector('#product-edit-form');
  assert.doesNotMatch(d.querySelector('main').textContent,/Somente consulta/);
  assert.equal(form.firstElementChild.className,'product-head');assert.equal(form.querySelector('.product-head [data-campo=nome] input').value,'Uranyx C68 Plus 24.512 - Azul AVULSO SALVADO');
  // O modo Consulta não muda: os campos continuam travados (form.read-only, sem clique).
  assert.ok(form.classList.contains('read-only'));
  for(const sel of ['[name=name]','[name=status]','[name=cost_price]','[name=length_cm]'])assert.equal(css(form.querySelector(sel)).pointerEvents,'none',sel);
  // Os outros títulos de grupo continuam; o MARKETING saiu com o traço, e Fotos | Embalagem e a Descrição
  // curta vêm logo abaixo das abas, na mesma ordem.
  assert.deepEqual([...form.querySelectorAll('.product-group-title')].filter(shown).map(t=>t.textContent),['DESCRIÇÃO','DIMENSÕES','CERTIFICADO','VENDA']);
  const aba=form.querySelector('[data-product-section=characteristics]');
  assert.doesNotMatch(aba.textContent,/MARKETING/i);
  // M-126: + Fotos salvado, o terceiro quadro da linha. M-251: + Fotos medidas, o quarto.
  assert.deepEqual([...aba.querySelectorAll('[data-campo]')].map(c=>c.dataset.campo),['fotos','embalagem','fotos_salvado','fotos_medidas']);
  assert.ok(aba.querySelector('.product-group-cells').nextElementSibling.classList.contains('product-descricao-curta'));
  assert.deepEqual([...form.querySelectorAll('[data-product-edit-tab]')].map(b=>b.textContent),['Envio','Especificações']);
  // O clique faz o mesmo de antes: volta à lista (com a busca), sem sobrar Fechar no alto.
  d.querySelector('header #product-edit-cancel').click();
  assert.equal(d.querySelector('#product-edit-form'),null);assert.equal(d.body.dataset.productEditor,'false');
  assert.equal(d.querySelector('#product-edit-cancel'),null);assert.deepEqual(visible(),[]);
  assert.equal(d.querySelector('#catalog-search [name=query]').value,'z0400');
  // As outras telas continuam com o Atualizar do canto (o Pedidos 2, desde a M-176, tem o da barra).
  d.querySelector('nav [data-page=stock]').click();assert.ok(visible().includes('Atualizar'));
  d.querySelector('nav [data-page=orders]').click();assert.ok(!visible().includes('Atualizar'));
  assert.equal(d.querySelector('#pv-bar [data-pv-refresh]').textContent.trim(),'Atualizar');
});

test('M-121: outside modo Consulta the Atualizar is also hidden with the product open, the Fechar (M-362: it saves) is top right, and the other screens keep it',async()=>{
  const {dom,document:d,requests}=await setup({products:[z0400()],consulta:{active:false}});
  dom.window.HTMLElement.prototype.scrollIntoView=()=>{};withRealCss(d);
  const css=el=>dom.window.getComputedStyle(el),shown=el=>!!el&&css(el).display!=='none';
  d.querySelector('nav [data-page=orders]').click();assert.ok(shown(d.getElementById('refresh')),'Atualizar nas outras telas');
  d.querySelector('nav [data-page=products]').click();d.querySelector('[data-edit-product="z0400"]').click();
  assert.equal(css(d.getElementById('refresh')).display,'none');assert.ok(shown(d.querySelector('header #product-edit-cancel')));
  fecharCadastro(d,{mexe:true});await ticks();
  assert.deepEqual(requests.map(r=>r.kind),['product.update']);assert.ok(d.querySelector('.product-list'));
  d.querySelector('nav [data-page=history]').click();assert.ok(shown(d.getElementById('refresh')));
  // O "Atualizar listagem" do painel da direita continua usando o mesmo botão.
  let clicked=0;d.getElementById('refresh').addEventListener('click',()=>clicked++);
  const rail=d.getElementById('rail-refresh');assert.ok(rail);rail.click();assert.equal(clicked,1);
});

test('M-111: Estrutura only in a kit, like Bling — Tipo de estoque Virtual only informs, the parts in the order of the code and the Produto composto line',async()=>{
  const e=await menusEditor(kit054(),{rules:regrasKit054(),others:pecas054()});
  const form=e.document.querySelector('#product-edit-form');
  assert.deepEqual([...form.querySelectorAll('[data-product-edit-tab]')].map(b=>b.textContent),['Envio','Especificações','Estrutura']);
  form.querySelector('[data-product-edit-tab=structure]').click();
  const sec=form.querySelector('[data-product-section=structure]');assert.equal(sec.hidden,false);
  // a) Tipo de estoque: a caixa de menu sem seta, Virtual marcado, só informa.
  assert.equal(e.cell('tipo_estoque').querySelector('label.p2-menu-cell').firstChild.textContent,'Tipo de estoque');
  assert.equal(e.caixa('tipo_estoque').textContent,'Virtual');assert.equal(e.caixa('tipo_estoque').querySelector('svg'),null);
  const menu=await e.abrir('tipo_estoque');
  assert.deepEqual(e.opcoes('tipo_estoque'),[['Virtual',true],['Físico',false]]);
  for(const i of menu.querySelectorAll('input'))assert.equal(i.disabled,true);
  e.caixa('tipo_estoque').click();await ticks();
  // b) a tabela, c) na ordem dos códigos do kit, d) a linha do produto composto (dados de 27/11).
  assert.deepEqual([...sec.querySelectorAll('thead th')].map(th=>th.textContent),['nº','Componente','Código (SKU)','Qtde','Estoque','Preço custo','Preço custo total','']);
  const linha=tr=>[...tr.cells].map(td=>td.querySelector('input:not([type=hidden])')?.value??td.textContent);
  assert.deepEqual([...sec.querySelectorAll('tbody tr')].map(linha),[
    ['1','Uranyx A17 Pro Max 12.128 - Branco','dg054.sp','1,00','193,00','630,00','630,00',''],
    ['2','Relógio Uranyx USW10','a004.sp','1,00','116,00','65,00','65,00',''],
    ['3','Uranyx Tag IOS/Android UAT001','a019.sp','1,00','98,00','22,00','22,00','']]);
  assert.deepEqual(linha(sec.querySelector('tfoot tr')),['','Produto composto','dg054.sp+a004.sp+a019.sp','','98,00','','717,00','']);
  for(const tr of sec.querySelectorAll('tbody tr'))assert.ok(tr.querySelector('[data-p2-estrutura-del] svg'));
  // e) o botão logo abaixo da tabela.
  assert.equal(sec.querySelector('.p2-estrutura-moldura').nextElementSibling.textContent,'+ Adicionar outro item');
  // 6) o que saiu da aba.
  assert.doesNotMatch(sec.textContent,/Preço venda|Motivo da alteração|Peças físicas da composição atual|Versão da estrutura|A capacidade é calculada|Adicionar componente/);
  for(const gone of ['[name=structure_reason]','.item-line','[data-add-item]','select[disabled]'])assert.equal(sec.querySelector(gone),null,gone);
  // Peça fora do código do kit vai depois, por ordem de código.
  const extra=await menusEditor(kit054({structure:{version:3,mode:'virtual',components:[{sku:'z9.sp',quantity:'1'},{sku:'a019.sp',quantity:'1'},{sku:'b1.sp',quantity:'1'},{sku:'dg054.sp',quantity:'1'}],expanded:[]}}),{rules:regrasKit054(),others:pecas054()});
  extra.document.querySelector('[data-product-edit-tab=structure]').click();
  assert.deepEqual([...extra.document.querySelectorAll('[data-product-section=structure] [data-p2-estrutura-sku]')].map(td=>td.textContent),['dg054.sp','a019.sp','b1.sp','z9.sp']);
  // Produto simples: sem a aba Estrutura (a composição guardada fica).
  const s=await menusEditor(dg115(),{rules:regrasDg115()});
  assert.equal(s.document.querySelector('[data-product-edit-tab=structure]'),null);assert.equal(s.document.querySelector('[data-campo=tipo_estoque]'),null);
});

test('M-111: Qtde, adding or removing a part redo the sums at once; saving asks the reason in a window and sends the structure by the rules of today',async()=>{
  const e=await menusEditor(kit054(),{rules:regrasKit054(),others:pecas054()});
  const d=e.document,sec=()=>d.querySelector('[data-product-section=structure]');
  d.querySelector('[data-product-edit-tab=structure]').click();
  const kit=()=>{const c=[...sec().querySelector('tfoot tr').cells].map(td=>td.textContent);return [c[4],c[6]];};
  const q=sec().querySelectorAll('[name=quantity]')[1];q.value='2';q.dispatchEvent(new e.w.Event('input',{bubbles:true}));
  assert.equal(sec().querySelectorAll('tbody tr')[1].querySelector('[data-p2-estrutura-total]').textContent,'130,00');
  // Estoque do kit = o menor (estoque ÷ Qtde), para baixo: 116 ÷ 2 = 58.
  assert.deepEqual(kit(),['58,00','782,00']);
  // Tirar a última peça: a tabela renumera e refaz.
  sec().querySelectorAll('[data-p2-estrutura-del]')[2].click();
  assert.equal(sec().querySelectorAll('tbody tr').length,2);assert.deepEqual(kit(),['58,00','760,00']);
  // + Adicionar outro item: a linha nova, com o seletor de peça de hoje na coluna Componente.
  sec().querySelector('[data-p2-estrutura-add]').click();
  const nova=sec().querySelectorAll('tbody tr')[2],sel=nova.querySelector('select[name=sku]');
  assert.ok(sel);assert.equal(nova.cells[0].textContent,'3');assert.ok(sel.closest('.p2-estrutura-comp'));
  sel.value='a019.sp';sel.dispatchEvent(new e.w.Event('change',{bubbles:true}));
  assert.deepEqual([...nova.cells].slice(2,7).map(td=>td.querySelector('input')?.value??td.textContent),['a019.sp','1,00','98,00','22,00','22,00']);
  assert.deepEqual(kit(),['58,00','782,00']);
  assert.equal(mudouM362(e),true);
  // Fechar: o motivo na janela; vai a composição com a quantidade guardada de quem não mudou.
  fecharCadastro(d);await ticks();
  const janela=d.getElementById('p2-estrutura-motivo');assert.ok(janela);assert.equal(e.requests.length,0);
  const motivo=janela.querySelector('[name=p2_estrutura_motivo]');assert.equal(motivo.maxLength,500);
  motivo.value='Kit com 2 relógios';motivo.dispatchEvent(new e.w.KeyboardEvent('keydown',{key:'Enter',bubbles:true,cancelable:true}));await ticks();
  assert.deepEqual(e.requests.map(r=>r.kind),['product.update']);
  assert.deepEqual(e.requests[0].payload.structure,{version:3,components:[{sku:'dg054.sp',quantity:'1.000'},{sku:'a004.sp',quantity:'2'},{sku:'a019.sp',quantity:'1'}],reason:'Kit com 2 relógios'});
  // Sem mexer na composição: nem janela nem estrutura (só a ordem da tela mudou, não a composição).
  const p=await menusEditor(kit054(),{rules:regrasKit054(),others:pecas054()});
  fecharCadastro(p.document,{mexe:true});await ticks();
  assert.equal(p.document.getElementById('p2-estrutura-motivo'),null);assert.equal('structure' in p.requests[0].payload,false);
  // Kit sem peça não grava; Qtde inválida também não.
  const z=await menusEditor(kit054(),{rules:regrasKit054(),others:pecas054()});
  for(const b of [...z.document.querySelectorAll('[data-p2-estrutura-del]')])b.click();
  fecharCadastro(z.document);await ticks();
  assert.equal(z.requests.length,0);assert.equal(avisoM362(z.document),'O produto composto precisa de pelo menos uma peça. Nada foi salvo.');
  const w=await menusEditor(kit054(),{rules:regrasKit054(),others:pecas054()});
  w.document.querySelector('[data-product-section=structure] [name=quantity]').value='0';
  fecharCadastro(w.document);await ticks();
  assert.equal(w.requests.length,0);assert.match(avisoM362(w.document),/^Qtde inválida em dg054\.sp: .* Nada foi salvo\.$/);
});

test('M-111: in modo Consulta Qtde, the trash and the button are off; a part without cost or stock counts as 0',async()=>{
  const c=await menusEditor(kit054(),{consulta:{active:true},rules:regrasKit054(),others:pecas054()});
  c.document.querySelector('[data-product-edit-tab=structure]').click();
  const sec=c.document.querySelector('[data-product-section=structure]');
  const travados=[...sec.querySelectorAll('[name=quantity],[data-p2-estrutura-del],[data-p2-estrutura-add]')];
  assert.equal(travados.length,7);for(const el of travados)assert.equal(el.disabled,true);
  sec.querySelector('[data-p2-estrutura-add]').click();sec.querySelector('[data-p2-estrutura-del]').click();
  assert.equal(sec.querySelectorAll('tbody tr').length,3);
  const semDados=[pecaM111('dg054.sp','Branco',193,null),{...pecaM111('a004.sp','Relógio',0,'65.0000'),balances:[]},pecaM111('a019.sp','Tag',98,'22.0000')];
  const z=await menusEditor(kit054(),{rules:regrasKit054(),others:semDados});
  const zs=z.document.querySelector('[data-product-section=structure]');
  assert.deepEqual([...zs.querySelectorAll('tbody tr')].map(tr=>[tr.querySelector('[data-p2-estrutura-estoque]').textContent,tr.querySelector('[data-p2-estrutura-custo]').textContent,tr.querySelector('[data-p2-estrutura-total]').textContent]),[['193,00','0,00','0,00'],['0,00','65,00','65,00'],['98,00','22,00','22,00']]);
  const fim=[...zs.querySelector('tfoot tr').cells].map(td=>td.textContent);
  assert.deepEqual([fim[4],fim[6]],['0,00','87,00']);
});

// M-358 (03/12/2026): embaixo das divisões, as abas Envio | Especificações | Estrutura (só no kit), uma por vez;
// ao abrir o cadastro, vem Envio. Trocar de aba não salva, não fecha nem conta como mudança; o erro de um campo
// de aba escondida abre a aba dele antes da mensagem.
const abasM358=d=>[...d.querySelectorAll('[data-product-edit-tab]')].map(b=>[b.textContent,b.getAttribute('aria-selected'),b.classList.contains('active')]);
const abertasM358=d=>[...d.querySelectorAll('[data-product-section]')].filter(s=>!s.hidden).map(s=>s.dataset.productSection);
const salvarM358=async(e,opcoes)=>{fecharCadastro(e.document,opcoes);await ticks(10);};
// O kit do pedido: 3 peças, 103,00 e 735,00.
const kitM358=(extra={})=>fullProduct({sku:'dg054.sp+a003.sp+a004.sp',name:'Uranyx A17 + Fone + Relógio',kind:'kit',price_table:null,structure:{version:1,mode:'virtual',components:[{sku:'dg054.sp',quantity:'1.000'},{sku:'a003.sp',quantity:'1.000'},{sku:'a004.sp',quantity:'1.000'}],expanded:[]},...extra});
const pecasM358=()=>[pecaM111('dg054.sp','Uranyx A17 Pro Max',160,'630.0000'),pecaM111('a003.sp','Fone',103,'40.0000'),pecaM111('a004.sp','Relógio',116,'65.0000')];

test('M-358: Envio opens first and only one tab shows at a time; switching tabs saves nothing, closes nothing and is not a change; the typed text stays; another product opens on Envio again',async()=>{
  const e=await menusEditor(dg115(),{rules:regrasDg115(),others:pecas054()});const d=e.document,form=()=>d.querySelector('#product-edit-form');
  assert.deepEqual(abasM358(d),[['Envio','true',true],['Especificações','false',false]]);
  assert.deepEqual(abertasM358(d),['shipping']);
  // A aba Envio: só as duas caixas de sempre, sem título; VENDA e o alto ficam sem elas.
  const envio=d.querySelector('[data-product-section=shipping]');
  assert.deepEqual([...envio.querySelectorAll('[data-campo]')].map(c=>[c.dataset.campo,c.querySelector('label').firstChild.textContent]),[['tag_envio','Tag de envio *'],['prioridade','Prioridade']]);
  assert.equal(envio.querySelector('h3'),null);assert.equal(d.querySelector('.product-head [data-campo=tag_envio],.product-head [data-campo=prioridade]'),null);
  assert.equal(e.caixa('tag_envio').textContent,'.ci');assert.equal(e.cell('codigo').querySelector('input').value,'dg115.ci','o Código segue com a tag');
  // O menu aberto numa aba fecha ao trocar de aba.
  await e.abrir('tag_envio');assert.ok(d.querySelector('[data-p2-menu-box=tag_envio]'));
  const antes=e.calls.length;
  for(const [id,nome] of [['characteristics','Especificações'],['shipping','Envio'],['characteristics','Especificações']]){
    d.querySelector(`[data-product-edit-tab=${id}]`).click();await ticks();
    assert.deepEqual(abertasM358(d),[id]);assert.deepEqual(abasM358(d).filter(a=>a[1]==='true'||a[2]).map(a=>a[0]),[nome]);
    assert.equal(mudouM362(e),false,'não é mudança');assert.equal(d.querySelector('[data-p2-menu-box]'),null);
  }
  assert.equal(e.requests.length,0);assert.equal(e.calls.length,antes);
  // O que foi digitado continua, e a tela redesenhada (a releitura) fica na aba em que a pessoa está.
  const nome=form().querySelector('[name=name]');nome.value='Nome digitado';
  d.querySelector('[data-product-edit-tab=shipping]').click();assert.equal(form().querySelector('[name=name]').value,'Nome digitado');
  d.querySelector('[data-product-edit-tab=characteristics]').click();e.w.eval('render()');
  assert.deepEqual(abertasM358(d),['characteristics']);assert.equal(form().querySelector('[name=name]').value,'Nome digitado','M-362: a releitura não apaga');
  // Fechar (M-362: salva) e abrir outro produto: Envio.
  fecharCadastro(d);await ticks();d.querySelector('[data-edit-product="a004.sp"]').click();await ticks();
  assert.deepEqual(abertasM358(d),['shipping']);
});

test('M-358: the tabs, the selos and the Estrutura table with the real CSS — tabs like the ones on top of the list, "3 fotos" and "4 vídeos" 12px/500 with 8px between, the theme header, everything centred but Componente, Qtde without a box',async()=>{
  const e=await menusEditor(kitM358(),{rules:regrasDg115({sku:'dg054.sp+a003.sp+a004.sp',sku_base:'dg054+a003+a004'}),others:pecasM358()});const d=e.document;
  withRealCss(d);const css=el=>e.w.getComputedStyle(el);
  assert.deepEqual(abasM358(d).map(a=>a[0]),['Envio','Especificações','Estrutura']);
  const aba=id=>d.querySelector(`[data-product-edit-tab=${id}]`);
  for(const id of ['shipping','structure']){const s=css(aba(id));assert.deepEqual([s.height,s.fontSize,s.fontWeight,s.lineHeight,s.padding,s.borderTopWidth,s.borderBottomWidth,s.borderRadius],['34px','14px','400','20px','6px 12px','1px','1px','8px'],id);}
  const lista=css(d.querySelector('#product-edit-form [role=tablist]'));assert.deepEqual([lista.gap,lista.marginBottom,lista.borderBottomWidth||'0px'],['8px','8px','0px']);
  assert.deepEqual([css(aba('structure')).backgroundColor,css(aba('structure')).borderTopColor],['rgb(255, 255, 255)','rgb(229, 231, 235)']);
  aba('structure').click();assert.deepEqual(abertasM358(d),['structure']);
  const t=d.querySelector('table.p2-estrutura'),texto=tr=>[...tr.cells].map(td=>td.querySelector('input:not([type=hidden])')?.value??td.textContent);
  assert.equal(t.tBodies[0].rows.length,3);assert.deepEqual(texto(t.tFoot.rows[0]),['','Produto composto','dg054.sp+a003.sp+a004.sp','','103,00','','735,00','']);
  for(const tr of t.rows)assert.deepEqual([...tr.cells].map(c=>css(c).textAlign),['center','left','center','center','center','center','center','center']);
  assert.deepEqual([css(t.tHead.rows[0]).height,css(t.tHead.rows[0].cells[1]).fontSize,css(t.tHead.rows[0].cells[1]).fontWeight],['28px','11px','700']);
  assert.deepEqual([...t.tFoot.rows[0].cells].map(c=>[css(c).fontWeight,css(c).backgroundColor]),Array(8).fill(['700','rgb(255, 255, 255)']));
  const q=css(t.querySelector('.p2-estrutura-qtde'));assert.equal(q.textAlign,'center');assert.match(q.borderTopColor+q.backgroundColor,/^(transparent|rgba\(0, 0, 0, 0\)){2}$/);
  // Os selos: os dois textos iguais, a 8px um do outro.
  const m=await mediaEditor(comLinha(),{media:{...mediaRow,fotos_count:3,videos_count:4}});withRealCss(m.document);
  const selo=m.selo('fotos'),s=el=>m.dom.window.getComputedStyle(el);assert.equal(selo.textContent,'3 fotos4 vídeos');assert.equal(s(selo).gap,'8px');
  for(const span of selo.children)assert.deepEqual([s(span).fontSize,s(span).fontWeight],['12px','500'],span.textContent);
});

test('M-358: a service shows only what it had (no DIMENSÕES, no Categoria, no Fotos medidas, no Estrutura); who only sees switches tabs with everything locked',async()=>{
  const s=await menusEditor(fullProduct({sku:'srv.1',name:'Conserto',kind:'service',price_table:null}),{rules:regrasDg115({sku:'srv.1',sku_base:'srv.1'})});
  withRealCss(s.document);
  assert.deepEqual(abasM358(s.document).map(a=>a[0]),['Envio','Especificações']);
  assert.deepEqual([...s.document.querySelectorAll('.product-group')].filter(g=>s.w.getComputedStyle(g).display!=='none').map(g=>g.dataset.grupo),['descricao','certificado','venda','envio','marketing']);
  assert.equal(s.cell('categoria').innerHTML,'');assert.equal(s.cell('fotos_medidas'),null);
  assert.ok(s.caixa('tag_envio'));assert.ok(s.caixa('prioridade'));
  const c=await menusEditor(kitM358(),{consulta:{active:true},rules:regrasDg115({sku:'dg054.sp+a003.sp+a004.sp',sku_base:'dg054+a003+a004',pode_editar:false}),others:pecasM358()});
  const d=c.document;assert.ok(d.querySelector('#product-edit-form.read-only'));assert.deepEqual(abertasM358(d),['shipping']);
  for(const campo of ['tag_envio','prioridade'])assert.equal(c.caixa(campo).disabled,true,campo);
  for(const id of ['characteristics','structure','shipping']){d.querySelector(`[data-product-edit-tab=${id}]`).click();assert.deepEqual(abertasM358(d),[id]);}
  for(const el of d.querySelectorAll('[data-product-section=structure] [name=quantity]'))assert.equal(el.disabled,true);
  d.querySelector('#product-edit-cancel').click();assert.ok(d.querySelector('.product-list'));assert.equal(c.requests.length,0);
});

test('M-358: an error in a field of a hidden tab opens the tab of the field before the message — parts of the kit, the server refusing the parts or the short description, and the Prioridade refused after the tab changed',async()=>{
  const abre=()=>menusEditor(kitM358(),{rules:regrasDg115({sku:'dg054.sp+a003.sp+a004.sp',sku_base:'dg054+a003+a004'}),others:pecasM358()});
  // A aba que estava aberta quando a mensagem apareceu.
  const naMensagem=e=>new Promise(r=>{const o=new e.w.MutationObserver(()=>{if(!avisoM362(e.document))return;o.disconnect();r([abertasM358(e.document).join(),avisoM362(e.document)]);});o.observe(e.document.querySelector('header .header-actions'),{childList:true});});
  const z=await abre();z.document.querySelector('[data-product-section=structure] [name=quantity]').value='0';
  await salvarM358(z);assert.deepEqual(abertasM358(z.document),['structure']);assert.match(avisoM362(z.document),/Qtde inválida em dg054\.sp/);assert.equal(z.requests.length,0);
  // Erro no alto (sempre à vista): a aba não muda.
  const custo=await abre();custo.document.querySelector('[name=cost_price]').value='abc';
  await salvarM358(custo);assert.deepEqual(abertasM358(custo.document),['shipping']);assert.match(avisoM362(custo.document),/^Custo \(R\$\) inválido/);
  // Recusas do servidor: o código do erro diz a aba.
  for(const [code,aba] of [['structure_review','structure'],['rich_text','characteristics'],['invalid_field','shipping'],['invalid_precision','shipping']]){
    const e=await abre(),plain=e.w.fetch;
    e.w.fetch=async(url,options)=>String(url)==='/api/erp-local/commands'?{ok:false,status:400,json:async()=>({code,message:'Recusado: '+code})}:plain(url,options);
    const visto=naMensagem(e);await salvarM358(e,{mexe:true});assert.deepEqual(await visto,[aba,'Recusado: '+code+' Nada foi salvo.']);
    assert.ok(e.document.getElementById('product-edit-aviso').classList.contains('error'));
  }
  // Número recusado com as peças também mexidas: o errado no alto (medida, custo), sempre à vista, não muda a aba;
  // com o alto certo, o errado é das peças (a Qtde, ou a conta de um kit dentro do kit): abre a Estrutura.
  for(const [code,campos,aba] of [
   ['invalid_precision',{gross_weight_kg:'0.4567'},'shipping'],['invalid_precision',{cost_price:'630,12345'},'shipping'],['invalid_number',{width_cm:'-1'},'shipping'],['invalid_number',{length_cm:'99999999'},'shipping'],
   ['invalid_precision',{gross_weight_kg:'0.456',cost_price:'630,1234'},'structure'],['invalid_precision',{quantity:'1,2345'},'structure'],['invalid_number',{quantity:'99999999'},'structure'],
  ]){
   const e=await abre(),plain=e.w.fetch,form=e.document.querySelector('#product-edit-form'),caso=JSON.stringify([code,campos]);let enviado;
   for(const [name,value] of Object.entries({quantity:'2,00',...campos}))form.querySelector(`[name=${name}]`).value=value;
   e.w.fetch=async(url,options)=>{if(String(url)!=='/api/erp-local/commands')return plain(url,options);enviado=JSON.parse(options.body);return {ok:false,status:422,json:async()=>({code,message:'Recusado: '+code})};};
   await salvarM358(e);const motivo=e.document.getElementById('p2-estrutura-motivo');
   motivo.querySelector('[name=p2_estrutura_motivo]').value='Conferência';const visto=naMensagem(e);motivo.querySelector('[data-p2-motivo="sim"]').click();
   assert.deepEqual(await visto,[aba,'Recusado: '+code+' Nada foi salvo.'],caso);assert.ok(enviado.payload.structure,caso);
  }
  // Prioridade: gravando, a pessoa troca de aba e o DaVinci recusa.
  const r=await prioridadeEditor(produtoM294('dg054.ci'),regrasM294('dg054.ci',{prioridade_opcoes:[opcaoM294('.sp','dg054.sp',155)]}));
  let solta;r.segurarPut=new Promise(ok=>{solta=ok;});r.recusa={status:409,body:{detail:{code:'x',message:'Prioridade recusada.'}}};
  await r.abrir('prioridade');await r.marcarTag('.sp');
  r.document.querySelector('[data-product-edit-tab=characteristics]').click();assert.deepEqual(abertasM358(r.document),['characteristics']);
  solta();await ticks(10);
  assert.deepEqual(abertasM358(r.document),['shipping']);assert.match(r.notice(),/recusada/);
});

test('M-112/M-358: the head grouped by affinity — DESCRIÇÃO, DIMENSÕES and CERTIFICADO, VENDA, every group with its title; Especificações opens with Fotos, Embalagem and the short description already open (M-121: no MARKETING title)',async()=>{
  const e=await mediaEditor(comLinha(),{media:{...mediaRow}});
  const d=e.document,head=d.querySelector('.product-head');
  const rows=[...head.querySelectorAll(':scope>.product-head-row')];
  assert.equal(rows.length,3);
  // M-126: o título de cada grupo numa faixa (.product-group-head). M-251: a de DIMENSÕES sem o "Fotos
  // medidas" (só o título, como as outras).
  const grupos=row=>[...row.children].map(g=>[g.dataset.grupo,g.querySelector(':scope>.product-group-head>.product-group-title').textContent,[...g.querySelectorAll(':scope>.product-group-head>[data-campo]')].map(c=>c.dataset.campo),[...g.querySelectorAll(':scope>.product-group-cells>[data-campo]')].map(c=>c.dataset.campo)]);
  // M-358: a 1ª linha com o título DESCRIÇÃO; DIMENSÕES à esquerda; VENDA sem a Tag de envio e a Prioridade.
  assert.deepEqual(grupos(rows[0]),[['descricao','DESCRIÇÃO',[],['nome','composicao','produto_modelo','produto_modelo_fabricante','cor','formato','codigo','situacao']]]);
  assert.deepEqual(grupos(rows[1]),[['dimensoes','DIMENSÕES',[],['comprimento','largura','altura','peso']],['certificado','CERTIFICADO',[],['ean','certificado','modelo','numero','validade','garantia']]]);
  // M-276: + NCM entre a Condição de venda e a DUIMP padrão.
  assert.deepEqual(grupos(rows[2]),[['venda','VENDA',[],['centro_custo','categoria','categoria_venda','condicao','custo','condicao_especial','ncm','duimp_padrao']]]);
  // O começo da aba Especificações: Fotos | Embalagem e, embaixo, a Descrição curta aberta. M-121: sem
  // o título MARKETING (nem o traço dele), logo abaixo das abas.
  const mk=d.querySelector('[data-product-section=characteristics]').firstElementChild;
  assert.equal(mk.dataset.grupo,'marketing');assert.equal(mk.querySelector('.product-group-title,h3'),null);
  assert.ok(mk.firstElementChild.classList.contains('product-group-cells'));
  assert.doesNotMatch(d.querySelector('[data-product-section=characteristics]').textContent,/MARKETING/i);
  // M-251: + Fotos medidas, a 4ª caixa.
  assert.deepEqual([...mk.querySelectorAll('.product-group-cells>[data-campo]')].map(c=>[c.dataset.campo,c.querySelector('label').firstChild.textContent]),[['fotos','Fotos'],['embalagem','Embalagem'],['fotos_salvado','Fotos salvado'],['fotos_medidas','Fotos medidas']]);
  assert.equal(e.selo('fotos').textContent,'3 fotos1 vídeo');
  const desc=mk.querySelector('.product-descricao-curta');
  assert.equal(desc.querySelector('.field-title').textContent,'Descrição curta');
  assert.ok(desc.querySelector('[data-rich-editor=short_description_html] [data-rich-body]'));
  assert.equal(desc.closest('details'),null,'sem a dobra de abrir e fechar');
  assert.equal(head.querySelector('[data-campo=fotos],[data-campo=embalagem],[data-campo=fotos_salvado],[data-campo=fotos_medidas]'),null);
  // Os rótulos de sempre (M-125: os obrigatórios com " *" — 11 desde a M-142; M-251: + Produto modelo
  // fabricante na 1ª linha, sem asterisco; o Fotos medidas saiu do título DIMENSÕES; M-276: + NCM, sem
  // asterisco, antes da DUIMP padrão; M-358: DIMENSÕES antes do CERTIFICADO, sem Tag de envio e Prioridade).
  assert.deepEqual([...head.querySelectorAll('[data-campo] label')].filter(l=>l.closest('[data-campo]').parentElement.closest('[data-campo]')===null).map(l=>l.firstChild.textContent),['Nome *','Composição','Produto modelo','Produto modelo fabricante','Cor','Formato','Código (SKU)','Situação','Comprimento (cm) *','Largura (cm) *','Altura (cm) *','Peso (kg) *','EAN','Certificado','Modelo do certificado *','Número','Validade','Garantia (meses)','Centro de custo *','Categoria *','Categoria de venda *','Condição','Custo (R$) *','Condição de venda','NCM','DUIMP padrão *']);
});

// M-362 (03/12/2026): o Fechar salva. O ERP de mentira guarda o produto de verdade (versão, chave do envio e o que
// foi gravado), para ver se algo se perde ou grava duas vezes. `banco.responde(body,grava)` troca uma resposta.
async function cadastroM362(product,{before,...opcoes}={}){
  const e=await menusEditor(product,opcoes),d=e.document,plain=e.w.fetch,copia=v=>JSON.parse(JSON.stringify(v));
  const banco={p:copia(product),enviados:[],feitos:new Map(),gravou:0,estados:0,responde:null};
  const json=(status,body)=>({ok:status<400,status,json:async()=>copia(body)});
  const grava=({operation_key,payload})=>{
    if(banco.feitos.has(operation_key))return json(200,{replayed:true});
    if(payload.version!==(banco.p.details.version||0))return json(409,{code:'product_conflict',message:'O produto mudou. Atualize antes de salvar.'});
    const {name,cost_price,...resto}=payload.data;
    banco.p.name=name;if(cost_price)banco.p.cost_price=cost_price;Object.assign(banco.p.details,resto,{version:payload.version+1});
    if(payload.structure)banco.p.structure={...banco.p.structure,version:payload.structure.version+1,components:payload.structure.components};
    banco.gravou++;banco.feitos.set(operation_key,true);return json(200,{replayed:false});
  };
  banco.outra=muda=>{muda(banco.p);banco.p.details.version=(banco.p.details.version||0)+1;};
  e.w.fetch=async(url,options)=>{
    if(url==='/api/erp-local/commands'){const body=JSON.parse(options.body);banco.enviados.push(body);const r=await banco.responde?.(body,grava,options);return r||grava(body);}
    if(url==='/api/erp-local/state'){banco.estados++;const s=await (await plain(url,options)).json();return json(200,{...s,products:s.products.map(p=>p.sku===product.sku?banco.p:p)});}
    if(url===`/api/erp-local/products/${encodeURIComponent(product.sku)}/full`)return json(200,banco.p);
    return plain(url,options);
  };
  // Prazos longos só disparam quando o teste manda.
  const relogio=[],real=e.w.setTimeout;e.w.setTimeout=(fn,ms,...a)=>ms>=4000?relogio.push({fn,ms}):real(fn,ms,...a);
  e.w.scrollTo=()=>{};
  const campo=name=>d.querySelector(`#product-edit-form [name="${name}"]`);
  return {...e,banco,json,campo,
    passa:ms=>{for(const t of relogio.splice(0).filter(t=>t.ms===ms||(relogio.push(t),false)))t.fn();},
    digita:(name,valor)=>{const i=campo(name);i.value=valor;i.dispatchEvent(new e.w.Event('input',{bubbles:true}));i.dispatchEvent(new e.w.Event('change',{bubbles:true}));},
    fechar:async(n=20)=>{fecharCadastro(d);await ticks(n);},
    janela:()=>d.getElementById('p2-sair'),
    responder:async(valor,n=20)=>{d.querySelector(`#p2-sair [data-p2-sair="${valor}"]`).click();await ticks(n);},
    aberto:()=>!!d.getElementById('product-edit-form'),aviso:()=>avisoM362(d),mudou:()=>mudouM362(e),
    descricao:html=>{const b=d.querySelector('[data-rich-editor=short_description_html] [data-rich-body]');b.innerHTML=html;b.dispatchEvent(new e.w.Event('input',{bubbles:true}));},
  };
}
const dg115M362=(extra={})=>dg115({details:{...fullDetails,version:4,length_cm:'16.0000',short_description_html:'<p>Curta</p>'},...extra});
const abreM362=(opcoes={})=>cadastroM362(dg115M362(),{rules:regrasDg115(),others:pecas054(),...opcoes});

test('M-362: Fechar sends once what was changed, goes back to the list and says only "Alterações salvas.", which leaves by itself; without a change, or with the change undone, it only closes',async()=>{
  const e=await abreM362(),d=e.document;
  // Nenhum botão de salvar; só o Fechar, no canto superior direito.
  assert.doesNotMatch(d.querySelector('#product-edit-form').textContent,/Salvar produto|Salvar alterações/);
  assert.equal(d.querySelectorAll('#product-edit-cancel').length,1);assert.equal(d.querySelector('header .header-actions #product-edit-cancel').textContent,'Fechar');
  // Sem mexer, e mexendo e desfazendo (número como número; a Descrição curta só se digitada e diferente).
  const mexidas=[['name','Outro nome',' Uranyx A17 Pro Max 12.128 - Vermelho '],['cost_price','640,00','630'],['length_cm','17','16.00']];
  for(const [name,novo,antes] of mexidas){assert.equal(e.mudou(),false,name);e.digita(name,novo);assert.equal(e.mudou(),true,name);e.digita(name,antes);assert.equal(e.mudou(),false,name+' desfeito');}
  const status=e.campo('status');status.click();assert.equal(e.mudou(),true);status.click();assert.equal(e.mudou(),false);
  e.descricao('<p>Outra</p>');assert.equal(e.mudou(),true);e.descricao('<p>Curta</p>');assert.equal(e.mudou(),false);
  await e.fechar();assert.equal(e.aberto(),false);assert.deepEqual([e.banco.enviados.length,e.aviso()],[0,'']);
  // Com mudança: um envio só, o mesmo que o Salvar mandava.
  d.querySelector('[data-edit-product="dg115.ci"]').click();await ticks();
  e.digita('name','Uranyx A17 Novo');e.digita('length_cm','18');await e.fechar();
  assert.equal(e.aberto(),false);assert.ok(d.querySelector('.product-list'));
  const [envio]=e.banco.enviados;assert.equal(e.banco.enviados.length,1);
  assert.deepEqual([envio.kind,envio.payload.sku,envio.payload.version,envio.payload.data.name,envio.payload.data.length_cm,'cost_price' in envio.payload.data],['product.update','dg115.ci',4,'Uranyx A17 Novo','18',false]);
  assert.deepEqual([e.banco.gravou,e.aviso(),d.getElementById('product-edit-aviso').getAttribute('role'),d.getElementById('notice').hidden],[1,'Alterações salvas.','status',true]);
  assert.match(d.querySelector('.product-list').textContent,/Uranyx A17 Novo/);
  e.passa(4000);assert.equal(e.aviso(),'');
});

test('M-362: each error keeps the product open with what was typed, in red under Fechar, saying nothing was saved; nothing is sent when the name is blank',async()=>{
  const e=await abreM362(),d=e.document;
  e.digita('name','  ');await e.fechar();
  assert.deepEqual([e.aviso(),e.banco.enviados.length,e.aberto()],['Preencha o nome (até 120 caracteres). Nada foi salvo.',0,true]);
  assert.equal(d.getElementById('product-edit-aviso').className,'error');assert.ok(d.querySelector('header .header-actions>#product-edit-aviso'));
  e.digita('name','x'.repeat(121));await e.fechar();assert.deepEqual([e.aviso(),e.banco.enviados.length],['Preencha o nome (até 120 caracteres). Nada foi salvo.',0]);
  e.digita('name','Digitado');e.digita('cost_price','abc');await e.fechar();
  assert.deepEqual([e.aviso(),e.banco.enviados.length],['Custo (R$) inválido: use um número, ex.: 630,00. Nada foi salvo.',0]);
  // Custo apagado: o ERP não apaga custo, então não fecha dizendo que salvou.
  e.digita('cost_price','');assert.equal(e.mudou(),true);await e.fechar();
  assert.deepEqual([e.aviso(),e.banco.enviados.length,e.aberto()],['Custo (R$) inválido: use um número, ex.: 630,00. Nada foi salvo.',0,true]);
  e.digita('cost_price','640,00');
  const recusas=[
    [400,{code:'invalid_field',message:'Preencha nome (até 120 caracteres).'},'Preencha o nome (até 120 caracteres). Nada foi salvo.'],
    [403,{code:'forbidden',message:'Enquanto o Bling cuida das contas, só administradores lançam.'},'Só o administrador altera. Nada foi salvo.'],
    [409,{code:'consulta',message:'Somente consulta: o cadastro continua sendo feito no Bling até a troca.'},'Somente consulta. Nada foi salvo.'],
    [400,{code:'invalid_precision',message:'Custo com casas demais.'},'Custo com casas demais. Nada foi salvo.'],
  ];
  for(const [status,body,texto] of recusas){
    e.banco.responde=()=>e.json(status,body);await e.fechar();
    assert.deepEqual([e.aviso(),e.aberto(),e.campo('name').value,e.campo('cost_price').value],[texto,true,'Digitado','640,00']);
    assert.doesNotMatch(d.querySelector('header').textContent+d.getElementById('notice').textContent,/Bling/);
  }
  // A próxima tentativa já vale; o vermelho sai.
  e.banco.responde=null;await e.fechar();assert.deepEqual([e.aviso(),e.aberto(),e.banco.gravou,e.banco.p.cost_price],['Alterações salvas.',false,1,'640.00']);
});

test('M-362: someone else saved meanwhile — the screen re-reads, the untouched field takes the new value, the typed one stays, and the next Fechar saves both',async()=>{
  const e=await abreM362();
  e.digita('name','Nome da pessoa');
  e.banco.outra(p=>{p.name='Nome de outro';p.details.length_cm='22.0000';});
  await e.fechar();
  assert.deepEqual([e.aviso(),e.aberto(),e.banco.gravou],['O produto mudou. Confira e clique em Fechar de novo. Nada foi salvo.',true,0]);
  assert.deepEqual([e.campo('name').value,Number(e.campo('length_cm').value.replace(',','.'))],['Nome da pessoa',22]);
  await e.fechar();
  assert.deepEqual([e.aviso(),e.banco.gravou,e.banco.p.name,Number(e.banco.p.details.length_cm)],['Alterações salvas.',1,'Nome da pessoa',22]);
});

test('M-362: no answer (network, 5xx, not JSON or 30 s) says "Não deu para confirmar…"; the next Fechar repeats the same send and nothing is saved twice',async()=>{
  const semResposta={
    rede:()=>{throw new TypeError('Failed to fetch');},
    '502':e=>e.json(502,{message:'x'}),
    'não JSON':()=>({ok:true,status:200,json:async()=>{throw new SyntaxError('<html>');}}),
  };
  for(const [caso,falha] of Object.entries(semResposta))for(const entrou of [false,true]){
    const e=await abreM362();e.digita('name','Novo');
    e.banco.responde=(body,grava)=>{if(entrou)grava(body);return falha(e);};
    await e.fechar();assert.deepEqual([e.aviso(),e.aberto(),e.campo('name').value],['Não deu para confirmar. Clique em Fechar de novo.',true,'Novo'],caso);
    e.banco.responde=null;await e.fechar();
    assert.deepEqual([e.aviso(),e.aberto(),e.banco.gravou,e.banco.p.name],['Alterações salvas.',false,1,'Novo'],caso);
    assert.equal(new Set(e.banco.enviados.map(b=>b.operation_key)).size,1,caso);assert.deepEqual(e.banco.enviados[1],e.banco.enviados[0],caso);
  }
  // O envio que não volta: em 30 s a tela solta e diz que não deu para confirmar.
  const e=await abreM362();e.digita('name','Novo');
  e.banco.responde=(body,grava,options)=>new Promise((_,no)=>options.signal.addEventListener('abort',()=>no(new Error('abort'))));
  await e.fechar();assert.deepEqual([e.aviso(),e.document.getElementById('product-edit-form').inert],['',true]);
  e.passa(30000);await ticks();assert.deepEqual([e.aviso(),e.document.getElementById('product-edit-form').inert],['Não deu para confirmar. Clique em Fechar de novo.',false]);
});

test('M-362: the repeated send answered "mudou" closes as saved when the product already has what was sent; with another value it stays; changed after the send, it re-reads first',async()=>{
  // Entrou sem guardar a chave (a resposta é "mudou"), e o produto já está como foi enviado.
  const e=await abreM362();e.digita('name','Novo');
  e.banco.responde=()=>{e.banco.outra(p=>{p.name='Novo';});throw new TypeError('rede');};
  await e.fechar();e.banco.responde=null;await e.fechar();
  assert.deepEqual([e.aviso(),e.aberto(),e.banco.gravou,e.banco.enviados.length],['Alterações salvas.',false,0,2]);
  // Era outra pessoa, com outro valor: fica.
  const f=await abreM362();f.digita('name','Novo');
  f.banco.responde=()=>{f.banco.outra(p=>{p.name='De outro';});throw new TypeError('rede');};
  await f.fechar();f.banco.responde=null;await f.fechar();
  assert.deepEqual([f.aviso(),f.campo('name').value,f.banco.gravou],['O produto mudou. Confira e clique em Fechar de novo. Nada foi salvo.','Novo',0]);
  await f.fechar();assert.deepEqual([f.banco.p.name,f.aviso()],['Novo','Alterações salvas.']);
  // Sem resposta, e a pessoa mexeu de novo: não repete o envio velho nem manda o novo por cima às cegas.
  const g=await abreM362();g.digita('name','Primeiro');
  g.banco.responde=(body,grava)=>{grava(body);throw new TypeError('rede');};
  await g.fechar();g.banco.responde=null;g.digita('name','Segundo');await g.fechar();
  assert.deepEqual([g.aviso(),g.banco.enviados.length,g.campo('name').value],['O produto mudou. Confira e clique em Fechar de novo.',1,'Segundo']);
  await g.fechar();assert.deepEqual([g.banco.gravou,g.banco.p.name,g.aviso()],[2,'Segundo','Alterações salvas.']);
  // Não tinha entrado: grava o de agora, uma vez.
  const h=await abreM362();h.digita('name','Primeiro');h.banco.responde=()=>{throw new TypeError('rede');};
  await h.fechar();h.banco.responde=null;h.digita('name','Segundo');await h.fechar();
  assert.deepEqual([h.banco.gravou,h.banco.p.name,h.aviso()],[1,'Segundo','Alterações salvas.']);
});

test('M-362: two clicks on Fechar send once; it waits for the field that saves by itself and stays if that one failed or did not answer',async()=>{
  const e=await abreM362(),d=e.document;e.digita('name','Novo');
  let solta;e.banco.responde=()=>new Promise(r=>{solta=()=>r(null);});
  fecharCadastro(d);fecharCadastro(d);await ticks();fecharCadastro(d);await ticks();
  assert.equal(e.banco.enviados.length,1);solta();await ticks(20);
  assert.deepEqual([e.banco.enviados.length,e.banco.gravou,e.aviso()],[1,1,'Alterações salvas.']);
  // A DUIMP (grava sozinha) ainda indo: o Fechar espera ela acabar.
  const duimp=async()=>{const c=await abreM362(),anterior=c.w.fetch,ir={};
    c.w.fetch=(url,o)=>o?.method==='PUT'?new Promise((r,no)=>{ir.ok=()=>r(anterior(url,o));ir.falha=()=>r(c.json(500,{}));}):anterior(url,o);
    c.document.querySelector('[data-p2-regra=duimp_padrao]').value='celular novo';c.document.querySelector('[data-p2-regra=duimp_padrao]').dispatchEvent(new c.w.Event('change',{bubbles:true}));
    return {c,ir};};
  const a=await duimp();a.c.digita('name','Novo');await a.c.fechar();
  assert.deepEqual([a.c.aberto(),a.c.banco.enviados.length],[true,0]);a.ir.ok();await ticks(20);
  assert.deepEqual([a.c.aberto(),a.c.banco.enviados.length,a.c.aviso()],[false,1,'Alterações salvas.']);
  // Falhou: fica, com o aviso do campo; o próximo Fechar já fecha.
  const b=await duimp();await b.c.fechar();b.ir.falha();await ticks(20);
  assert.equal(b.c.aberto(),true);assert.match(b.c.notice(),/Não consegui gravar/);
  await b.c.fechar();assert.equal(b.c.aberto(),false);
  // Não respondeu em 30 s: não prende a tela.
  const c=await duimp();await c.c.fechar();c.c.passa(30000);await ticks(20);
  assert.deepEqual([c.c.aberto(),c.c.aviso()],[true,'Não deu para confirmar. Clique em Fechar de novo.']);
  await c.c.fechar();assert.equal(c.c.aberto(),false);
});

const kitM362=(opcoes={})=>cadastroM362(kit054({details:{...fullDetails,version:2}}),{rules:regrasKit054(),others:pecas054(),...opcoes});
const motivoM362=async(e,texto)=>{const j=e.document.getElementById('p2-estrutura-motivo');assert.ok(j);if(texto===null)j.querySelector('[data-p2-motivo=nao]').click();else{j.querySelector('[name=p2_estrutura_motivo]').value=texto;j.querySelector('[data-p2-motivo=sim]').click();}await ticks(20);};

test('M-362: the parts of a kit ask for the reason; cancelled, it stays and nothing is sent; someone else adding a part does not lose it nor the typed Qtde',async()=>{
  const e=await kitM362(),d=e.document,linha=sku=>[...d.querySelectorAll('[data-p2-estrutura-linha]')].find(r=>r.querySelector('[name=sku]').value===sku);
  const q=linha('a004.sp').querySelector('[name=quantity]');q.value='1';assert.equal(e.mudou(),false,'1 = 1,00');q.value='2';assert.equal(e.mudou(),true);
  await e.fechar();await motivoM362(e,null);
  assert.deepEqual([e.aberto(),e.banco.enviados.length,linha('a004.sp').querySelector('[name=quantity]').value],[true,0,'2']);
  // Outra pessoa tirou a a019 e pôs outra peça; aqui foi a Qtde da a004.
  e.banco.outra(p=>{p.structure={...p.structure,version:p.structure.version+1,components:[{sku:'dg054.sp',quantity:'1'},{sku:'a004.sp',quantity:'1'},{sku:'z9.sp',quantity:'3'}]};});
  await e.fechar();await motivoM362(e,'Dois relógios');
  assert.deepEqual([e.aviso(),e.banco.gravou],['O produto mudou. Confira e clique em Fechar de novo. Nada foi salvo.',0]);
  assert.deepEqual([...d.querySelectorAll('[data-p2-estrutura-linha]')].map(r=>[r.querySelector('[name=sku]').value,Number(r.querySelector('[name=quantity]').value.replace(',','.'))]),[['dg054.sp',1],['a004.sp',2],['z9.sp',3]]);
  await e.fechar();await motivoM362(e,'Dois relógios');
  assert.deepEqual([e.aviso(),e.banco.gravou],['Alterações salvas.',1]);
  assert.deepEqual(e.banco.p.structure.components.map(c=>[c.sku,Number(c.quantity)]),[['dg054.sp',1],['a004.sp',2],['z9.sp',3]]);
  // Sem resposta: repete com o motivo já dado, sem perguntar de novo.
  const f=await kitM362();f.document.querySelectorAll('[data-p2-estrutura-del]')[2].click();assert.equal(f.mudou(),true);
  f.banco.responde=()=>{throw new TypeError('rede');};await f.fechar();await motivoM362(f,'Sem tag');
  assert.equal(f.aviso(),'Não deu para confirmar. Clique em Fechar de novo.');f.banco.responde=null;await f.fechar();
  assert.equal(f.document.getElementById('p2-estrutura-motivo'),null);
  assert.deepEqual([f.banco.gravou,f.banco.enviados.map(b=>b.payload.structure.reason),f.aviso()],[1,['Sem tag','Sem tag'],'Alterações salvas.']);
});

test('M-362: leaving through the menus, the browser back or another product asks "Salvar as alterações?" — Cancelar stays, Não salvar goes on, Salvar saves and goes on, and with an error stays',async()=>{
  const popped=e=>new Promise(r=>e.w.addEventListener('popstate',()=>setTimeout(r,0),{once:true}));
  const saidas={
    'menu do ERP':{sair:async e=>{e.document.querySelector('nav [data-page=orders]').click();},foi:e=>e.document.body.dataset.screen==='orders'},
    'menu do alto':{sair:async e=>{e.document.querySelector('[data-menu-target=stock]').click();},foi:e=>e.document.body.dataset.screen==='stock'},
    'voltar':{sair:async e=>{const volta=popped(e);e.document.getElementById('back').click();await volta;await new Promise(r=>setTimeout(r,20));},foi:e=>!e.aberto(),depois:()=>new Promise(r=>setTimeout(r,20))},
    'abrir outro produto':{sair:async e=>{const ev=new e.w.Event('message');Object.defineProperties(ev,{data:{value:{tipo:'erp-abrir-produto',sku:'a004.sp'}},origin:{value:e.w.location.origin},source:{value:e.w.parent}});e.w.dispatchEvent(ev);},foi:e=>e.document.getElementById('product-edit-form')?.dataset.sku==='a004.sp'},
  };
  for(const [nome,{sair,foi,depois=async()=>{}}] of Object.entries(saidas)){
    // Sem mudança: sai direto.
    const s=await abreM362();await sair(s);await ticks(20);await depois();assert.deepEqual([s.janela(),foi(s),s.banco.enviados.length],[null,true,0],nome);
    const e=await abreM362();e.digita('name','Digitado');
    await sair(e);await ticks();
    const janela=e.janela();assert.ok(janela,nome);assert.match(janela.textContent,/Salvar as alterações\?/);
    assert.deepEqual([...janela.querySelectorAll('[data-p2-sair]')].map(b=>b.textContent),['Cancelar','Não salvar','Salvar']);
    await e.responder('');await depois();assert.deepEqual([foi(e),e.campo('name')?.value,e.banco.enviados.length],[false,'Digitado',0],nome+': Cancelar');
    // Salvar com erro: fica, com o digitado.
    e.banco.responde=()=>e.json(400,{code:'x',message:'Recusado.'});
    await sair(e);await ticks();await e.responder('sim');await depois();assert.deepEqual([foi(e),e.campo('name')?.value,e.aviso()],[false,'Digitado','Recusado. Nada foi salvo.'],nome+': erro');
    e.banco.responde=null;
    await sair(e);await ticks();await e.responder('sim');await depois();await ticks(20);
    assert.deepEqual([foi(e),e.banco.gravou,e.banco.p.name,e.aviso()],[true,1,'Digitado','Alterações salvas.'],nome+': Salvar');
    const n=await abreM362();n.digita('name','Digitado');n.banco.responde=()=>n.json(400,{code:'x',message:'Recusado.'});await n.fechar();assert.equal(n.aviso(),'Recusado. Nada foi salvo.');n.banco.enviados.length=0;
    await sair(n);await ticks();await n.responder('nao');await depois();await ticks(20);
    assert.deepEqual([foi(n),n.banco.enviados.length,n.aviso(),n.mudou()],[true,0,'',false],nome+': Não salvar');
    // Deu erro e a pessoa desfez: sai sem perguntar, e o erro não vai junto.
    const z=await abreM362();z.digita('name','');await z.fechar();assert.match(z.aviso(),/^Preencha o nome/);z.digita('name',dg115M362().name);
    await sair(z);await ticks(20);await depois();assert.deepEqual([z.janela(),foi(z),z.aviso()],[null,true,''],nome+': desfeito');
  }
});

test('M-362: changing Categoria or Tag de envio with a change asks the same; Salvar saves, stays in the product and goes on with the swap',async()=>{
  const opcoes={bulk:()=>null,previa:()=>({body:{itens:[]}}),troca:()=>({body:{itens:[]}})};
  const e=await abreM362(opcoes),trocas=()=>e.mine('/api/erp-local/catalog/bulk-category').length;
  const categoria=async()=>{await e.abrir('categoria');await e.marcar('categoria','Celular Kit');};
  e.digita('name','Digitado');await categoria();assert.ok(e.janela());assert.equal(trocas(),0);
  await e.responder('');assert.deepEqual([trocas(),e.campo('name').value],[0,'Digitado']);
  await categoria();await e.responder('sim',30);
  assert.deepEqual([e.banco.gravou,e.banco.p.name,trocas(),e.aberto()],[1,'Digitado',1,true]);
  const n=await abreM362(opcoes);n.digita('name','Digitado');
  await n.abrir('tag_envio');await n.marcar('tag_envio','.sp');await n.responder('nao');
  assert.deepEqual([n.banco.enviados.length,n.mine('/api/produtos/trocar-tag/previa').length,n.campo('name').value],[0,1,dg115M362().name]);
});

test('M-362: F5 or closing the tab warns only with a change; Enter neither saves nor closes; switching tabs is not a change; any redraw keeps what was typed',async()=>{
  const e=await abreM362(),d=e.document,sair=()=>{const ev=new e.w.Event('beforeunload',{cancelable:true});e.w.dispatchEvent(ev);return ev.defaultPrevented;};
  assert.equal(sair(),false);
  for(const id of ['characteristics','shipping','characteristics'])d.querySelector(`[data-product-edit-tab=${id}]`).click();
  assert.deepEqual([e.mudou(),sair(),e.banco.enviados.length],[false,false,0]);
  e.digita('name','Digitado');e.digita('length_cm','19');e.campo('status').click();e.descricao('<p>Nova</p>');assert.equal(sair(),true);
  const nome=e.campo('name');nome.dispatchEvent(new e.w.KeyboardEvent('keydown',{key:'Enter',bubbles:true,cancelable:true}));
  const envio=new e.w.Event('submit',{bubbles:true,cancelable:true});d.getElementById('product-edit-form').dispatchEvent(envio);await ticks();
  assert.deepEqual([envio.defaultPrevented,e.aberto(),e.banco.enviados.length],[true,true,0]);
  // Atualizar, atualização ao vivo, qualquer redesenho: fica tudo.
  const marcado=e.campo('status').checked;e.w.eval('render()');await e.w.eval('refresh()');await ticks();
  assert.deepEqual([e.campo('name').value,e.campo('length_cm').value,e.campo('status').checked,d.querySelector('[data-rich-editor=short_description_html] [data-rich-body]').innerHTML],['Digitado','19',marcado,'<p>Nova</p>']);
  await e.fechar();const {data}=e.banco.enviados[0].payload;assert.deepEqual([e.banco.enviados.length,data.name,data.length_cm,data.short_description_html,e.mudou(),sair()],[1,'Digitado','19','<p>Nova</p>',false,false]);
});

test('M-362: the one-minute re-read and the live stock wait while there is a change; undone or saved, they go on',async()=>{
  let minuto;
  const e=await setup({consulta:{active:true,commands:['product.update']}},undefined,{before:w=>{const real=w.setInterval;w.setInterval=(fn,ms,...a)=>{if(ms===60000)minuto=fn;return real(fn,ms,...a);};}}),d=e.document,w=e.dom.window;
  let estados=0;const plain=w.fetch;Object.defineProperty(d,'hidden',{value:false});w.fetch=(url,o)=>{if(url==='/api/erp-local/state')estados++;return plain(url,o);};w.HTMLElement.prototype.scrollIntoView=()=>{};
  d.querySelector('nav [data-page=products]').click();d.querySelector('[data-edit-product]').click();
  const nome=d.querySelector('#product-edit-form [name=name]'),antes=nome.value;
  minuto();await ticks();assert.equal(estados,1);assert.equal(w.__erp('stockStateRule()'),true);
  d.querySelector('#product-edit-form [name=name]').value='Digitado';minuto();await ticks();assert.equal(estados,1);assert.equal(w.__erp('stockStateRule()'),false);
  d.querySelector('#product-edit-form [name=name]').value=antes;minuto();await ticks();assert.equal(estados,2);
});

test('M-362: a service saves the same way; who only sees just closes; Trocar código takes what was typed to the new code',async()=>{
  const s=await cadastroM362(fullProduct({sku:'srv.1',name:'Conserto',kind:'service',price_table:null}),{rules:regrasDg115({sku:'srv.1',sku_base:'srv.1'})});
  s.digita('name','Conserto de tela');await s.fechar();assert.deepEqual([s.banco.enviados.length,s.banco.p.name,s.aviso()],[1,'Conserto de tela','Alterações salvas.']);
  const c=await cadastroM362(dg115M362(),{rules:regrasDg115({pode_editar:false}),consulta:{active:true}});
  c.campo('name').value='Não grava';assert.equal(c.mudou(),false);await c.fechar();assert.deepEqual([c.aberto(),c.banco.enviados.length,c.janela(),c.aviso()],[false,0,null,'']);
  const r=await abreM362();r.digita('name','Digitado');r.document.getElementById('product-rename-open').click();
  r.document.querySelector('[name=product_rename_to]').value='dg116.ci';
  r.banco.responde=body=>{if(body.kind!=='product.rename')return null;r.banco.p.sku='dg116.ci';return r.json(200,{sku:'dg116.ci'});};
  r.document.querySelector('[data-rename-confirm]').click();await ticks(20);
  assert.deepEqual([r.document.getElementById('product-edit-form').dataset.sku,r.campo('name').value,r.mudou()],['dg116.ci','Digitado',true]);
});

// O envio que entrou no ERP, mas a resposta não chegou.
const entrouM362=(body,grava)=>{grava(body);throw new TypeError('rede');};
// O voltar do navegador (sem clique na tela), e o que grava sozinho recusado ao sair da caixa (o "change" da saída).
const voltarM362=async e=>{const volta=new Promise(r=>e.w.addEventListener('popstate',()=>setTimeout(r,0),{once:true}));e.w.history.back();await volta;await new Promise(r=>setTimeout(r,20));};
const duimpM362=(e,valor='a|b')=>{const i=e.document.querySelector('[data-p2-regra=duimp_padrao]');i.addEventListener('blur',()=>i.dispatchEvent(new e.w.Event('change',{bubbles:true})),{once:true});i.focus();i.value=valor;return i;};
const apertaM362=(e,alvo)=>{alvo.dispatchEvent(new e.w.Event('pointerdown',{bubbles:true}));const a=e.document.activeElement;if(a!==alvo&&a?.closest?.('#product-edit-form'))a.blur();alvo.click();};
const teclaM362=(e,alvo)=>{alvo.dispatchEvent(new e.w.KeyboardEvent('keydown',{key:'Enter',bubbles:true,cancelable:true}));alvo.click();};

test('M-362: after a send without an answer, what went in it stays a change until it is known whether it went in — typed back to the original, it is saved, kept by any redraw and asked about when leaving',async()=>{
  // Custo errado que entrou sem resposta, corrigido para o de antes: o errado não fica.
  const e=await abreM362();e.digita('cost_price','6300,00');e.banco.responde=entrouM362;await e.fechar();e.banco.responde=null;
  assert.deepEqual([e.aviso(),Number(e.banco.p.cost_price)],['Não deu para confirmar. Clique em Fechar de novo.',6300]);
  e.digita('cost_price','630,00');assert.equal(e.mudou(),true);
  await e.fechar();assert.deepEqual([e.aviso(),e.aberto(),e.campo('cost_price').value],['O produto mudou. Confira e clique em Fechar de novo.',true,'630,00']);
  await e.fechar();assert.deepEqual([e.aviso(),e.aberto(),Number(e.banco.p.cost_price),e.banco.gravou],['Alterações salvas.',false,630,2]);
  // Pelo voltar do navegador: pergunta; a releitura espera e, se vier outra, o corrigido fica na caixa.
  const v=await abreM362();v.digita('cost_price','6300,00');v.banco.responde=entrouM362;await v.fechar();v.banco.responde=null;v.digita('cost_price','630,00');
  assert.equal(v.w.eval('stockStateRule()'),false);await v.w.eval('refresh()');await ticks();assert.deepEqual([v.campo('cost_price').value,v.mudou()],['630,00',true]);
  await voltarM362(v);assert.ok(v.janela());await v.responder('sim');assert.deepEqual([v.aberto(),v.aviso()],[true,'O produto mudou. Confira e clique em Fechar de novo.']);
  await v.fechar();assert.deepEqual([v.aviso(),Number(v.banco.p.cost_price)],['Alterações salvas.',630]);
  // Relida no meio, sem correção: o produto já tem o que foi enviado, fecha como salvo.
  const r=await abreM362();r.digita('name','Novo');r.banco.responde=entrouM362;await r.fechar();r.banco.responde=null;await r.w.eval('refresh()');await ticks();
  await r.fechar();assert.deepEqual([r.aviso(),r.aberto(),r.banco.gravou,r.banco.p.name],['Alterações salvas.',false,1,'Novo']);
  // Não tinha entrado: grava o corrigido, e o envio velho que chegar atrasado é recusado (a versão é outra).
  const a=await abreM362();a.digita('cost_price','6300,00');let velho;a.banco.responde=(body,grava)=>{velho=()=>grava(body);throw new TypeError('rede');};await a.fechar();a.banco.responde=null;
  a.digita('cost_price','630,00');await a.fechar();assert.deepEqual([a.aviso(),a.aberto()],['Alterações salvas.',false]);
  assert.equal(velho().status,409);assert.equal(Number(a.banco.p.cost_price),630);
  // Chegou atrasado entre a releitura e o envio: o corrigido continua na caixa e o próximo Fechar o grava.
  const t=await abreM362();t.digita('cost_price','6300,00');t.banco.responde=(body,grava)=>{velho=()=>grava(body);throw new TypeError('rede');};await t.fechar();
  t.digita('cost_price','630,00');t.banco.responde=()=>{t.banco.responde=null;velho();return null;};
  await t.fechar();assert.deepEqual([t.aviso(),t.campo('cost_price').value],['O produto mudou. Confira e clique em Fechar de novo. Nada foi salvo.','630,00']);
  await t.fechar();assert.deepEqual([t.aviso(),Number(t.banco.p.cost_price)],['Alterações salvas.',630]);
  // As peças do kit: a Qtde corrigida e a peça tirada e posta de volta.
  const k=await kitM362(),linha=sku=>[...k.document.querySelectorAll('[data-p2-estrutura-linha]')].find(r=>r.querySelector('[name=sku]').value===sku),qtde=(sku,v)=>{linha(sku).querySelector('[name=quantity]').value=v;};
  qtde('a004.sp','10');k.banco.responde=entrouM362;await k.fechar();await motivoM362(k,'Erro');k.banco.responde=null;
  qtde('a004.sp','1,00');assert.equal(k.mudou(),true);await k.fechar();assert.equal(linha('a004.sp').querySelector('[name=quantity]').value,'1,00');
  await k.fechar();await motivoM362(k,'Correção');
  assert.deepEqual([k.aviso(),k.banco.p.structure.components.map(c=>[c.sku,Number(c.quantity)]).sort()],['Alterações salvas.',[['a004.sp',1],['a019.sp',1],['dg054.sp',1]]]);
  const m=await kitM362({others:[...pecas054(),pecaM111('z9.sp','Capa',5,'3.0000')]}),linhas=()=>[...m.document.querySelectorAll('[data-p2-estrutura-linha]')],codigo=r=>r.querySelector('[name=sku]').value;
  const poe=sku=>{m.document.querySelector('[data-p2-estrutura-add]').click();const r=linhas().at(-1);r.querySelector('select[name=sku]').value=sku;r.querySelector('[name=quantity]').value='1';},tira=sku=>linhas().find(r=>codigo(r)===sku).querySelector('[data-p2-estrutura-del]').click();
  poe('z9.sp');tira('a019.sp');m.banco.responde=entrouM362;await m.fechar();await motivoM362(m,'Erro');m.banco.responde=null;assert.equal(m.aviso(),'Não deu para confirmar. Clique em Fechar de novo.');
  tira('z9.sp');poe('a019.sp');await m.fechar();assert.deepEqual(linhas().map(codigo).sort(),['a004.sp','a019.sp','dg054.sp']);
  await m.fechar();await motivoM362(m,'Correção');assert.deepEqual([m.aviso(),m.banco.p.structure.components.map(c=>c.sku).sort()],['Alterações salvas.',['a004.sp','a019.sp','dg054.sp']]);
});

test('M-362: "Não salvar" forgets the send without an answer — the next product opened by the browser back, and the same one, close without a false "O produto mudou"',async()=>{
  const e=await abreM362();await e.fechar();e.document.querySelector('[data-edit-product="a004.sp"]').click();await ticks();await e.fechar();
  e.document.querySelector('[data-edit-product="dg115.ci"]').click();await ticks();e.digita('name','Novo');e.banco.responde=entrouM362;await e.fechar();e.banco.responde=null;
  await voltarM362(e);await e.responder('nao');await new Promise(r=>setTimeout(r,20));assert.equal(e.aberto(),false);
  await voltarM362(e);assert.equal(e.document.getElementById('product-edit-form').dataset.sku,'a004.sp');
  await e.fechar();assert.deepEqual([e.aberto(),e.aviso()],[false,'']);
  // No próprio produto, pela Categoria.
  const n=await abreM362({bulk:()=>null});n.digita('name','Novo');n.banco.responde=entrouM362;await n.fechar();n.banco.responde=null;
  await n.abrir('categoria');await n.marcar('categoria','Celular Kit');await n.responder('nao',30);assert.equal(n.mudou(),false);
  await n.fechar();assert.deepEqual([n.aberto(),n.aviso()],[false,'']);
});

test('M-362: "Salvar" on the way out is like Fechar — a field that saves by itself refused while leaving keeps the product open, with its error; an error already seen before does not hold Fechar nor Salvar, by mouse or keyboard',async()=>{
  const erro=/não pode ter "\|"/;
  // O voltar do navegador com a DUIMP recusada ao sair da caixa; "Salvar" apertado com o mouse.
  const e=await abreM362();e.digita('name','Novo');duimpM362(e);await voltarM362(e);assert.ok(e.janela());
  apertaM362(e,e.document.querySelector('#p2-sair [data-p2-sair=sim]'));await ticks(20);
  assert.deepEqual([e.aberto(),e.banco.enviados.length,e.document.getElementById('notice').hidden],[true,0,false]);assert.match(e.notice(),erro);
  await e.fechar();assert.deepEqual([e.aviso(),e.banco.p.name],['Alterações salvas.','Novo']);
  // Pelo menu do ERP, com a gravação falhando com a janela aberta.
  const m=await abreM362(),anterior=m.w.fetch;let falha;m.w.fetch=(url,o)=>o?.method==='PUT'?new Promise(r=>{falha=()=>r(m.json(500,{}));}):anterior(url,o);
  m.digita('name','Novo');duimpM362(m,'celular novo');apertaM362(m,m.document.querySelector('nav [data-page=orders]'));await ticks();assert.ok(m.janela());falha();await ticks();
  apertaM362(m,m.document.querySelector('#p2-sair [data-p2-sair=sim]'));await ticks(20);
  assert.deepEqual([m.aberto(),m.banco.enviados.length,m.document.getElementById('notice').hidden],[true,0,false]);assert.match(m.notice(),/Não consegui gravar/);
  // O erro que já estava na tela não segura: o Fechar e o "Salvar" pelo teclado.
  const t=await abreM362(),campo=t.document.querySelector('[data-p2-regra=duimp_padrao]');
  campo.dispatchEvent(new t.w.Event('pointerdown',{bubbles:true}));duimpM362(t).blur();assert.match(t.notice(),erro);
  teclaM362(t,t.document.getElementById('product-edit-cancel'));await ticks(20);assert.equal(t.aberto(),false);
  const s=await abreM362();s.digita('name','Novo');s.document.querySelector('[data-p2-regra=duimp_padrao]').dispatchEvent(new s.w.Event('pointerdown',{bubbles:true}));duimpM362(s).blur();
  await voltarM362(s);teclaM362(s,s.document.querySelector('#p2-sair [data-p2-sair=sim]'));await ticks(20);assert.deepEqual([s.aberto(),s.banco.gravou],[false,1]);
  // Recusada pelo próprio aperto no Fechar: fica; o seguinte fecha.
  const f=await abreM362();duimpM362(f);apertaM362(f,f.document.getElementById('product-edit-cancel'));await ticks(20);assert.equal(f.aberto(),true);assert.match(f.notice(),erro);
  apertaM362(f,f.document.getElementById('product-edit-cancel'));await ticks(20);assert.equal(f.aberto(),false);
});

test('M-362: outside DaVinci the second click of a double click on Fechar, which lands on Voltar, does not reopen the product; a later Voltar does',async()=>{
  const e=await abreM362(),d=e.document,clica=(id,detail)=>d.getElementById(id).dispatchEvent(new e.w.MouseEvent('click',{bubbles:true,cancelable:true,detail}));
  clica('product-edit-cancel',1);await ticks(20);assert.equal(e.aberto(),false);
  clica('back',2);await new Promise(r=>setTimeout(r,40));assert.equal(e.aberto(),false);
  clica('back',1);await new Promise(r=>setTimeout(r,40));assert.equal(e.aberto(),true);
});

// M-124…M-126 (28/11/2026): no cadastro, cada medida com as caixas Real e Anúncio; os 14 campos
// obrigatórios marcados (só na tela); os quadros Fotos medidas e Fotos salvado, por produto.
const NOMES_ANUNCIO={comprimento_anuncio_cm:'Comprimento anúncio (cm)',largura_anuncio_cm:'Largura anúncio (cm)',altura_anuncio_cm:'Altura anúncio (cm)',peso_anuncio_kg:'Peso anúncio (kg)'};
const regrasM124=(extra={})=>({...regrasVazias,comprimento_anuncio_cm:null,largura_anuncio_cm:null,altura_anuncio_cm:null,peso_anuncio_kg:null,...extra});
const pastaQuadro=(base,quadro)=>`/Produtos 2/Fotos por produto/${base}/${quadro==='medidas'?'Fotos medidas':'Fotos salvado'}`;
const quadroM126=(base,quadro,extra={})=>({quadro,titulo:quadro==='medidas'?'Fotos medidas':'Fotos salvado',sku_base:base,fotos_path:null,fotos_url:null,fotos_count:null,videos_count:null,midias_contadas_em:null,pasta_destino:pastaQuadro(base,quadro),...extra});
const midiasM126=(sku,base,{pode_editar=true,medidas={},salvado={}}={})=>({sku,sku_base:base,pode_editar,quadros:{medidas:quadroM126(base,'medidas',medidas),salvado:quadroM126(base,'salvado',salvado)}});
// O PUT das medidas do anúncio como o servidor (routers/produto_regras._medida): vírgula ou ponto, milhar
// com ponto; vazio apaga; texto que não é número ou negativo = 400 medida_invalida com o nome da caixa.
function medidaComoServidor(campo,v){
  const nome=NOMES_ANUNCIO[campo],naoNumero={erro:`${nome}: digite um número (ex.: 100,00).`};
  if(v===null||(typeof v==='string'&&!v.trim()))return {v:null};
  let t=String(v).trim().replace(/ /g,'');
  if(t.includes(',')&&t.includes('.')){if(t.lastIndexOf(',')<t.lastIndexOf('.'))return naoNumero;t=t.replace(/\./g,'');}
  t=t.replace(',','.');
  if(!/^-?\d+(\.\d+)?$/.test(t))return naoNumero;
  return Number(t)<0?{erro:`${nome}: não pode ser negativo.`}:{v:Number(t)};
}
async function cadastroM124(product,{rules,midias,midiasStatus=200,embedded=true,consulta,media=null,segurar=null}={}){
  const ctx=await setup({products:[product],categories:categoriasM73,...(consulta?{consulta}:{})});
  const w=ctx.dom.window,calls=[],posted=[];w.HTMLElement.prototype.scrollIntoView=()=>{};
  const parent={postMessage:(m,origin)=>posted.push([JSON.parse(JSON.stringify(m)),origin])};
  if(embedded){Object.defineProperty(w,'parent',{configurable:true,get:()=>parent});w.document.body.classList.add('embedded');}
  const data=rules?JSON.parse(JSON.stringify(rules)):null,plain=w.fetch;
  const reply=(st,body)=>({ok:st<400,status:st,json:async()=>JSON.parse(JSON.stringify(body??null))});
  w.fetch=async(url,options={})=>{
    url=String(url);const path=url.split('?')[0],method=options.method||'GET',body=options.body?JSON.parse(options.body):undefined;
    if(path==='/api/produto-regras/lista')return reply(404,{});
    if(!['/api/produto-regras/','/api/produto-midias/','/api/pricing/mega/products/'].some(p=>path.startsWith(p)))return plain(url,options);
    calls.push({url,method,body,credentials:options.credentials});
    if(path.startsWith('/api/produto-midias/'))return midiasStatus>=400||!midias?reply(midiasStatus>=400?midiasStatus:503,{detail:{code:'sem_permissao'}}):reply(200,midias);
    if(path.startsWith('/api/pricing/mega/products/'))return media?reply(200,media):reply(404,{});
    if(!data)return reply(503,{});
    if(method==='PUT'){
      if(segurar)await segurar;
      for(const [k,v] of Object.entries(body)){
        if(!(k in NOMES_ANUNCIO)){data[k]=v;continue;}
        const r=medidaComoServidor(k,v);if(r.erro)return reply(400,{detail:{code:'medida_invalida',message:r.erro}});data[k]=r.v;
      }
    }
    return reply(200,comoServidorM142(data));
  };
  ctx.document.querySelector('nav [data-page=products]').click();ctx.document.querySelector(`[data-edit-product="${product.sku}"]`).click();
  await ticks();
  const from=(m,source=parent,origin='http://127.0.0.1:8765')=>{const ev=new w.Event('message');Object.defineProperties(ev,{data:{value:m},source:{value:source},origin:{value:origin}});w.dispatchEvent(ev);};
  const cell=campo=>ctx.document.querySelector(`[data-campo=${campo}]`);
  const real=campo=>cell(campo).querySelector('.p2-medida-par [data-p2-medida-real] input');
  const anuncio=campo=>cell(campo).querySelector('.p2-medida-par [data-p2-medida-anuncio]');
  const change=(el,value)=>{el.value=value;el.dispatchEvent(new w.Event('change',{bubbles:true}));};
  const type=(el,value)=>{el.value=value;el.dispatchEvent(new w.Event('input',{bubbles:true}));};
  const selo=campo=>cell(campo).querySelector('.p2-midia, .p2-midia-none');
  // A caixa de cada campo (input ou a caixa de menu) e a marca do obrigatório ("vazio", "ok" ou sem marca).
  const caixa=campo=>campo in {comprimento:1,largura:1,altura:1,peso:1}?real(campo):cell(campo).querySelector('input,[data-p2-menu]');
  const marca=campo=>caixa(campo).getAttribute('data-p2-obrigatorio');
  return {...ctx,w,calls,posted,parent,data,from,cell,real,anuncio,change,type,selo,caixa,marca,notice:()=>ctx.document.getElementById('notice').textContent,puts:()=>calls.filter(c=>c.method==='PUT')};
}
const MEDIDAS=['comprimento','largura','altura','peso'];
// O exemplo da M-124: b001 "Kit 6 Malas Lisa M2 - Branco", medidas 20, 15, 8 e 0,5 (mala, com linha e Modelo, sem certificado).
const linhaB001={...linhaUranyx,id:'LB1',nome:'Kit 6 Malas Lisa M2',codigos:['b001'],departamento:'Mala',centro_custo_id:'MAL',centro_custo:'Mala',categoria_venda:'Kit 6 Malas'};
const b001=(extra={})=>fullProduct({sku:'b001',name:'Kit 6 Malas Lisa M2 - Branco',cost_price:'150.0000',category:{version:1,id:'c1',path:[{name:'Malas'}]},details:{...fullDetails,length_cm:'20.000',width_cm:'15.000',height_cm:'8.000',gross_weight_kg:'0.500'},price_table:{line:'b001',line_name:'Kit 6 Malas Lisa M2',department:'Mala',pricing_id:'LB1',ean:'',certificate:'',certificate_number:'',certificate_valid_until:'',model:'M2',warranty_months:3,priority:'',photos_url:'',packaging_url:''},...extra});
const regrasB001=(extra={})=>regrasM124({sku:'b001',sku_base:'b001',centro_custo_id:null,centro_custo:null,centro_custo_herdado:{id:'MAL',nome:'Mala'},centro_custo_origem:'do departamento da linha da Tabela de Preços',linha:JSON.parse(JSON.stringify(linhaB001)),duimp_herdada:'mala importada pela duimp 26BR0007777777-7',modelo_efetivo:null,modelo_origem:null,modelo_travado:false,...extra});
// M-210/M-211 (01/12/2026): b001 não tem certificado — o "Modelo do certificado" vem vazio do DaVinci (o M2
// da linha não aparece mais; o modelo da mala é o Produto modelo).
const semMedidas={...fullDetails,length_cm:null,width_cm:null,height_cm:null,gross_weight_kg:null};
const z0400M125=()=>z0400Produto({cost_price:'1000.0000',details:{...semMedidas,status:'inactive'}});
const regrasZ0400M125=()=>regrasM124(z0400Regras({duimp_herdada:null}));
const dg115M125=(extra={})=>dg115({category:{version:1,path:[]},details:semMedidas,price_table:{line:'dg115',line_name:'Uranyx A17 Pro Max',department:'Celular',pricing_id:'L115',ean:'7908855913175',certificate:'Anatel',certificate_number:'25081-26-18234',certificate_valid_until:'20/02/2028',model:'USM003',warranty_months:12,priority:'ci',photos_url:'',packaging_url:''},...extra});
// M-142: o certificado de um produto como o GET do DaVinci devolve (bloco certificado). dg115.ci = o
// exemplo do pedido: USM003, Anatel 07197-26-18234 e 30/07/2028, ligado pela coluna SKU (travados).
const certUSM003={id:'F-USM003',rotulo:'smartphone 4G — USM003 — Anatel 07197-26-18234',tipo:'Anatel',numero:'07197-26-18234',validade:'30/07/2028',fim:'2028-07-30',modelo:'USM003',produto:'smartphone 4G',garantia_meses:null};
const certDoProduto=(familia,origem,c=null,kit=false)=>({familia,origem,...(c||{id:null,rotulo:null,tipo:null,numero:null,validade:null,fim:null,modelo:null,produto:null,garantia_meses:null}),kit,dica_kit:kit?`herdado do ${familia}; mude no produto`:null,nota:`Escolha uma das certificações de Importação › Certificações. Vale para todos os produtos cujo código começa por ${familia} (todas as tags e os kits).`});
const regrasDg115M125Base=(extra={})=>regrasM124(regrasDg115({linha:{...JSON.parse(JSON.stringify(linhaUranyx)),id:'L115',nome:'Uranyx A17 Pro Max',codigos:['dg115']},...extra}));
const regrasDg115M125=()=>regrasDg115M125Base({modelo_efetivo:'USM003',modelo_origem:'certificado',modelo_travado:true,certificado:certDoProduto('dg115','coluna_sku',certUSM003)});

test('M-124: b001 — each measure keeps its label, gets the "Real | Anúncio" subtitle and two boxes; Real is the field of today (from Bling, locked in modo Consulta) and Anúncio comes empty from the DaVinci, white and typable',async()=>{
  const e=await cadastroM124(b001(),{rules:regrasB001(),midias:midiasM126('b001','b001'),consulta:{active:true}});
  const d=e.document;withRealCss(d);
  const css=el=>e.w.getComputedStyle(el);
  assert.deepEqual(MEDIDAS.map(c=>e.cell(c).querySelector('label').firstChild.textContent),['Comprimento (cm) *','Largura (cm) *','Altura (cm) *','Peso (kg) *']);
  for(const campo of MEDIDAS){
    const label=e.cell(campo).querySelector('label'),parts=[...label.children].map(c=>c.className);
    // Rótulo, subtítulo (Real à esquerda, Anúncio à direita) e as duas caixas, nessa ordem.
    assert.deepEqual(parts,['p2-medida-sub','p2-medida-par'],campo);
    assert.deepEqual([...label.querySelector('.p2-medida-sub').children].map(s=>s.textContent),['Real','Anúncio']);
    const caixas=[...label.querySelectorAll('.p2-medida-par input')];
    assert.equal(caixas.length,2);assert.equal(caixas[0],e.real(campo));assert.equal(caixas[1],e.anuncio(campo));
  }
  // Real: o campo de hoje (mesmas colunas e valores, travado no modo Consulta, em cinza).
  assert.deepEqual(MEDIDAS.map(c=>[e.real(c).name,e.real(c).type,e.real(c).value]),[['length_cm','number','20'],['width_cm','number','15'],['height_cm','number','8'],['gross_weight_kg','number','0.5']]);
  for(const c of MEDIDAS){assert.equal(css(e.real(c)).pointerEvents,'none');assert.equal(css(e.real(c)).backgroundColor,'rgb(246, 247, 249)');}
  // Anúncio: vazio em todos (nada copiado do Real), sem name, branco e digitável no modo Consulta.
  assert.deepEqual(MEDIDAS.map(c=>[e.anuncio(c).name,e.anuncio(c).value,e.anuncio(c).disabled,e.anuncio(c).readOnly,e.anuncio(c).dataset.p2MedidaAnuncio]),[['','',false,false,'comprimento_anuncio_cm'],['','',false,false,'largura_anuncio_cm'],['','',false,false,'altura_anuncio_cm'],['','',false,false,'peso_anuncio_kg']]);
  for(const c of MEDIDAS){const s=css(e.anuncio(c));assert.equal(s.pointerEvents,'auto');assert.equal(s.backgroundColor,'rgb(255, 255, 255)');assert.equal(e.anuncio(c).getAttribute('aria-label'),NOMES_ANUNCIO[e.anuncio(c).dataset.p2MedidaAnuncio]);}
  assert.match(e.anuncio('comprimento').title,/Comprimento anúncio \(cm\): a medida que vai no anúncio \(opcional/);assert.match(e.anuncio('comprimento').title,/código b001 em todas as tags/);
  // As oito caixas: mesma altura, letra e borda das outras, recuo de 4px; subtítulo 11px/400 cinza em linha de 12px.
  for(const box of MEDIDAS.flatMap(c=>[e.real(c),e.anuncio(c)])){const s=css(box);assert.deepEqual([s.height,s.fontSize,s.borderTopWidth,s.borderRadius,s.paddingLeft,s.paddingRight],['28px','12px','0.75px','4px','4px','4px']);}
  const sub=css(e.cell('comprimento').querySelector('.p2-medida-sub'));
  assert.deepEqual([sub.display,sub.gridTemplateColumns,sub.gap,sub.fontSize,sub.fontWeight,sub.lineHeight,sub.color],['grid','repeat(2,minmax(0,1fr))','6px','11px','400','12px','rgb(107, 114, 128)']);
  const par=css(e.cell('comprimento').querySelector('.p2-medida-par'));
  assert.deepEqual([par.display,par.gridTemplateColumns,par.gap],['grid','repeat(2,minmax(0,1fr))','6px']);
  // O administrador digita "100,00" no Anúncio do Comprimento e sai da caixa: grava SÓ essa chave, na hora.
  e.change(e.anuncio('comprimento'),'100,00');await ticks();
  assert.deepEqual(e.puts(),[{url:'/api/produto-regras/b001?linha=LB1&categoria=Malas',method:'PUT',body:{comprimento_anuncio_cm:'100,00'},credentials:'same-origin'}]);
  assert.equal(e.anuncio('comprimento').value,'100,00');assert.equal(e.real('comprimento').value,'20');
  assert.match(e.notice(),/Comprimento anúncio \(cm\) de b001: 100,00\./);
  // Nada vai ao ERP (product.update) e o cadastro não fica "sujo".
  assert.deepEqual(e.requests,[]);assert.equal(mudouM362(e),false);
  // O mesmo número de outro jeito não grava de novo; em branco apaga.
  e.change(e.anuncio('comprimento'),' 100 ');await ticks();
  assert.equal(e.puts().length,1);assert.equal(e.anuncio('comprimento').value,'100,00');
  e.change(e.anuncio('comprimento'),'  ');await ticks();
  assert.deepEqual(e.puts().at(-1).body,{comprimento_anuncio_cm:null});assert.equal(e.anuncio('comprimento').value,'');
  assert.match(e.notice(),/Comprimento anúncio \(cm\) de b001 em branco\./);
  // Peso com vírgula; vazio que já era vazio não chama o DaVinci.
  e.change(e.anuncio('peso'),'0,5');await ticks();
  assert.deepEqual(e.puts().at(-1).body,{peso_anuncio_kg:'0,5'});assert.equal(e.anuncio('peso').value,'0,50');
  const antes=e.puts().length;e.change(e.anuncio('altura'),'');await ticks();assert.equal(e.puts().length,antes);
  // Texto que não é número (ou negativo): o DaVinci recusa, a caixa volta ao valor anterior e a tela diz o motivo.
  e.change(e.anuncio('peso'),'abc');await ticks();
  assert.equal(e.anuncio('peso').value,'0,50');assert.equal(e.notice(),'Peso anúncio (kg): digite um número (ex.: 100,00).');
  assert.ok(d.getElementById('notice').classList.contains('error'));
  e.change(e.anuncio('largura'),'-1');await ticks();
  assert.equal(e.anuncio('largura').value,'');assert.equal(e.notice(),'Largura anúncio (cm): não pode ser negativo.');
  assert.equal(e.data.largura_anuncio_cm,null);assert.equal(e.data.peso_anuncio_kg,0.5);
  // Enter sai da caixa (sem enviar o formulário); Esc volta ao gravado.
  const enter=new e.w.KeyboardEvent('keydown',{key:'Enter',bubbles:true,cancelable:true});e.anuncio('altura').dispatchEvent(enter);assert.equal(enter.defaultPrevented,true);
  e.anuncio('peso').value='9';e.anuncio('peso').dispatchEvent(new e.w.KeyboardEvent('keydown',{key:'Escape',bubbles:true}));assert.equal(e.anuncio('peso').value,'0,50');
  assert.deepEqual(e.requests,[]);
});

test('M-124: Salvar produto sends only the Real (as today) and never the Anúncio; who is not admin sees the Anúncio locked; without the DaVinci it stays locked and empty; a kit has its own',async()=>{
  const e=await cadastroM124(b001(),{rules:regrasB001({comprimento_anuncio_cm:100,peso_anuncio_kg:0.5}),midias:midiasM126('b001','b001')});
  assert.equal(e.anuncio('comprimento').value,'100,00');assert.equal(e.anuncio('peso').value,'0,50');assert.equal(e.anuncio('largura').value,'');
  // A Real continua editável fora do modo Consulta e vai pelo Fechar.
  e.real('comprimento').value='21';
  fecharCadastro(e.document);await ticks();
  assert.deepEqual(e.requests.map(r=>r.kind),['product.update']);
  const data=e.requests[0].payload.data;
  assert.equal(data.length_cm,'21');assert.equal(data.width_cm,'15.000');assert.equal(data.gross_weight_kg,'0.500');
  for(const k of Object.keys(NOMES_ANUNCIO))assert.equal(k in data,false,k);
  assert.doesNotMatch(JSON.stringify(e.requests),/anuncio/);
  assert.equal(e.puts().length,0,'o Salvar produto não grava o Anúncio');
  // Quem não é administrador vê o Anúncio travado (com o valor), e a dica diz por quê.
  const viewer=await cadastroM124(b001(),{rules:regrasB001({comprimento_anuncio_cm:100,pode_editar:false}),midias:midiasM126('b001','b001')});
  for(const c of MEDIDAS)assert.equal(viewer.anuncio(c).disabled,true);
  assert.equal(viewer.anuncio('comprimento').value,'100,00');assert.match(viewer.anuncio('comprimento').title,/Só o administrador altera\./);
  viewer.change(viewer.anuncio('comprimento'),'5');await ticks();assert.equal(viewer.puts().length,0);
  // Sem resposta do DaVinci: travado e vazio, com a dica; a Real continua igual.
  const off=await cadastroM124(b001(),{midias:midiasM126('b001','b001')});
  for(const c of MEDIDAS){assert.equal(off.anuncio(c).disabled,true);assert.equal(off.anuncio(c).value,'');}
  assert.match(off.anuncio('altura').title,/Não consegui ler do DaVinci agora/);assert.equal(off.real('altura').value,'8');
  // O kit tem o seu (a chave do kit, pelo código dele).
  const kit=await cadastroM124(kitUranyx(),{rules:regrasM124(regrasUranyx({altura_anuncio_cm:12.5})),midias:midiasM126('dg019.ra+a020.ra','dg019+a020')});
  assert.equal(kit.anuncio('altura').value,'12,50');
  kit.change(kit.anuncio('altura'),'13');await ticks();
  assert.equal(kit.puts()[0].url,'/api/produto-regras/dg019.ra%2Ba020.ra?linha=L19&categoria=Celular+Kit');assert.deepEqual(kit.puts()[0].body,{altura_anuncio_cm:'13'});
  // Serviço não tem medidas (nem as caixas novas).
  const srv=await cadastroM124(fullProduct({sku:'srv.1',name:'Conserto',kind:'service'}),{rules:regrasM124(),midias:midiasM126('srv.1','srv.1')});
  assert.equal(srv.document.querySelector('[data-p2-medida-anuncio],[data-campo=fotos_medidas]'),null);
});

test('M-124: when one Anúncio box finishes saving, what is being typed in another Anúncio box stays',async()=>{
  let solta;const segurar=new Promise(r=>{solta=r;});
  const e=await cadastroM124(b001(),{rules:regrasB001(),midias:midiasM126('b001','b001'),segurar});
  e.change(e.anuncio('comprimento'),'100');
  assert.equal(e.anuncio('comprimento').getAttribute('aria-busy'),'true');
  e.anuncio('largura').focus();e.anuncio('largura').value='3';
  solta();await ticks();
  assert.equal(e.anuncio('comprimento').value,'100,00');assert.equal(e.anuncio('comprimento').hasAttribute('aria-busy'),false);
  assert.equal(e.anuncio('largura').value,'3','o que a pessoa digita não é apagado');
});

test('M-125/M-141: the required fields (11 since M-142) get " *" and the empty mark, by the examples z0400, dg115.ci and b001; since M-141 no red border (the box looks like any other); nothing else changes',async()=>{
  // M-142: Certificado, Número e Validade saíram da lista dos 14 (não são mais obrigatórios): sobram 11.
  const OBRIGATORIOS=['modelo','comprimento','largura','altura','peso','centro_custo','categoria','categoria_venda','tag_envio','custo','duimp_padrao'];
  const vazios=e=>OBRIGATORIOS.filter(c=>e.marca(c)==='vazio');
  // z0400 (inativo, sem linha na Tabela de Preços).
  const z=await cadastroM124(z0400M125(),{rules:regrasZ0400M125(),midias:midiasM126('z0400','z0400'),consulta:{active:true}});
  // M-211: sem certificado, o Modelo do certificado fica vazio e travado, sem " *" e sem a marca.
  assert.deepEqual(vazios(z),['comprimento','largura','altura','peso','categoria_venda','tag_envio','duimp_padrao']);
  assert.deepEqual([z.caixa('modelo').value,z.caixa('modelo').disabled,z.marca('modelo'),z.cell('modelo').querySelector('label').firstChild.textContent],['',true,null,'Modelo do certificado']);
  assert.deepEqual(['centro_custo','categoria','custo'].map(c=>[z.marca(c),z.caixa(c).textContent||z.caixa(c).value]),[['ok','Celular'],['ok','Celular'],['ok','1.000,00']]);
  assert.equal(z.caixa('categoria_venda').textContent,'—');assert.equal(z.caixa('tag_envio').textContent,'—');
  for(const campo of ['certificado','numero','validade'])assert.equal(z.cell(campo).querySelector('[data-p2-obrigatorio]'),null,campo);
  // dg115.ci: só as quatro medidas e a Categoria ("Sem categoria"); o Modelo vem do certificado (USM003).
  const dg=await cadastroM124(dg115M125(),{rules:regrasDg115M125(),midias:midiasM126('dg115.ci','dg115')});
  assert.deepEqual(vazios(dg),['comprimento','largura','altura','peso','categoria']);
  assert.deepEqual([dg.caixa('modelo').value,dg.caixa('categoria').textContent,dg.caixa('categoria_venda').textContent,dg.caixa('tag_envio').textContent,dg.caixa('custo').value,dg.caixa('duimp_padrao').value,dg.caixa('duimp_padrao').placeholder],['USM003','Sem categoria','Regular','.ci','630,00','','celular importado pela duimp 26BR0003333333-3']);
  // b001 (mala, medidas 20, 15, 8 e 0,5; sem certificado, M-211: o Modelo do certificado vazio e sem marca): só a Tag de envio ("—").
  const b=await cadastroM124(b001(),{rules:regrasB001(),midias:midiasM126('b001','b001')});
  assert.deepEqual(vazios(b),['tag_envio']);
  // " *" só nos 11 (e no Nome); o resto sem (EAN, Cor, Formato, Código, Situação, Certificado, Número, Validade, Condição, Condição de venda).
  // M-211: b001 não tem certificado — o "Modelo do certificado" fica sem o " *" (o dg115.ci, com certificado, tem).
  const rotulos=[...b.document.querySelectorAll('.product-head [data-campo] label,[data-product-section=shipping] [data-campo] label')].filter(l=>l.closest('[data-campo]').parentElement.closest('[data-campo]')===null).map(l=>l.firstChild.textContent.trim());
  assert.equal(b.cell('modelo').querySelector('label').firstChild.textContent,'Modelo do certificado');assert.equal(dg.cell('modelo').querySelector('label').firstChild.textContent,'Modelo do certificado *');
  assert.deepEqual(rotulos.filter(t=>t.endsWith(' *')),['Nome *','Comprimento (cm) *','Largura (cm) *','Altura (cm) *','Peso (kg) *','Centro de custo *','Categoria *','Categoria de venda *','Custo (R$) *','DUIMP padrão *','Tag de envio *']);
  // M-276: o NCM também não é obrigatório.
  for(const campo of ['ean','cor','formato','codigo','situacao','certificado','numero','validade','condicao','condicao_especial','ncm'])assert.equal(b.cell(campo).querySelector('[data-p2-obrigatorio]'),null,campo);
  // A caixa Anúncio nunca é marcada, nem vazia.
  for(const c of MEDIDAS)assert.equal(z.anuncio(c).hasAttribute('data-p2-obrigatorio'),false);
  // Sem o atributo required do HTML em lugar nenhum.
  for(const e of [z,dg,b])assert.equal(e.document.querySelector('#product-edit-form [required]'),null);
  // M-141: nenhuma caixa fica com a borda rgb(220,38,38) por estar vazia — a borda é a de sempre,
  // rgb(229,231,235), com a mesma espessura, raio e fundo (branco no digitável, cinza no travado).
  withRealCss(z.document);
  const s=el=>z.w.getComputedStyle(el);
  for(const campo of OBRIGATORIOS){const c=s(z.caixa(campo));assert.deepEqual([c.borderTopColor,c.borderTopWidth,c.borderRadius],['rgb(229, 231, 235)','0.75px','4px'],campo);}
  for(const c of MEDIDAS)assert.equal(s(z.anuncio(c)).borderTopColor,'rgb(229, 231, 235)');
  // Fundo: a DUIMP digitável no modo Consulta (branca); a medida Real travada (cinza). M-211: o Modelo do
  // certificado do produto sem certificado, travado (cinza).
  assert.equal(s(z.caixa('duimp_padrao')).backgroundColor,'rgb(255, 255, 255)');assert.equal(s(z.caixa('modelo')).backgroundColor,'rgb(246, 247, 249)');
  assert.equal(s(z.real('comprimento')).backgroundColor,'rgb(246, 247, 249)');
  // Com foco, o obrigatório vazio fica como a caixa não obrigatória com foco (a Anúncio).
  z.caixa('duimp_padrao').focus();const foco=s(z.caixa('duimp_padrao')).borderTopColor;z.anuncio('comprimento').focus();
  assert.equal(foco,s(z.anuncio('comprimento')).borderTopColor);
  // O vermelho que não é de obrigatório continua (a lixeira da Estrutura); nenhuma regra pinta a marca.
  const css=fs.readFileSync(path.join(assets,'bling-layout.css'),'utf8');
  assert.doesNotMatch(css,/\[data-p2-obrigatorio[^\]]*\][^{]*\{[^}]*rgb\(220,\s*38,\s*38\)/);
});

test('M-125: the hint only on the listed fields and only while empty; inherited values count as filled; what did not arrive is not marked',async()=>{
  const z=await cadastroM124(z0400M125(),{rules:regrasZ0400M125(),midias:midiasM126('z0400','z0400'),consulta:{active:true}});
  // M-211: sem certificado, o Modelo do certificado só tem a dica "Sem certificado: vazio." (como Número e
  // Validade), sem a frase do obrigatório e sem dica no bloco do campo.
  assert.equal(z.caixa('modelo').title,'Sem certificado: vazio.');assert.equal(z.cell('modelo').querySelector('label').hasAttribute('title'),false);
  // Certificado, Número e Validade: sem dica de obrigatório.
  for(const campo of ['certificado','numero','validade']){assert.doesNotMatch(z.caixa(campo).title,/Obrigatório/,campo);assert.equal(z.cell(campo).querySelector('label').hasAttribute('title'),false,campo);}
  // Medidas: na caixa Real e no bloco dela (não no Anúncio); Custo idem quando vazio.
  for(const c of MEDIDAS){assert.equal(z.real(c).title,'Obrigatório. Vem do Bling até a troca.');assert.equal(z.real(c).closest('[data-p2-medida-real]').title,'Obrigatório. Vem do Bling até a troca.');assert.doesNotMatch(z.anuncio(c).title,/Obrigatório/);}
  // Categoria de venda (M-143: sem linha, a nota do caso + a frase).
  assert.equal(z.caixa('categoria_venda').title,'Categorias de Contas Celular (pelo centro de custo Celular).\nObrigatório. Sem linha na Tabela de Preços, fica guardada no produto.');
  assert.equal(z.cell('categoria_venda').querySelector('label').title,z.caixa('categoria_venda').title);
  // Os outros obrigatórios ficam marcados sem frase nova (Tag de envio, DUIMP).
  assert.doesNotMatch(z.caixa('tag_envio').title+z.caixa('duimp_padrao').title,/Obrigatório/);
  // Preenchidos: sem a frase (a de hoje continua). dg115.ci: o Modelo vem do certificado, travado.
  const dg=await cadastroM124(dg115M125(),{rules:regrasDg115M125(),midias:midiasM126('dg115.ci','dg115')});
  assert.equal(dg.caixa('modelo').title,'Vem do certificado (smartphone 4G — USM003 — Anatel 07197-26-18234): com número, o modelo é o dele e trava. Para digitar, tire o certificado.');
  assert.equal(dg.cell('modelo').querySelector('label').hasAttribute('title'),false);
  assert.doesNotMatch(dg.caixa('categoria_venda').title,/Obrigatório/);assert.equal(dg.cell('categoria_venda').querySelector('label').hasAttribute('title'),false);
  assert.equal(dg.caixa('custo').hasAttribute('title'),false);assert.equal(dg.cell('custo').querySelector('label').hasAttribute('title'),false);
  // Herdados contam como preenchidos: Centro de custo do departamento e a DUIMP da categoria de venda.
  assert.ok(dg.caixa('centro_custo').classList.contains('is-herdado'));assert.equal(dg.marca('centro_custo'),'ok');
  assert.equal(dg.marca('duimp_padrao'),'ok');
  // Sem centro (nem herdado) e sem DUIMP (nem herdada): marcados vazios.
  const vazio=await cadastroM124(dg115M125(),{rules:regrasM124(regrasDg115({centro_custo_herdado:null,centro_custo_origem:null,duimp_herdada:null})),midias:midiasM126('dg115.ci','dg115')});
  assert.equal(vazio.marca('centro_custo'),'vazio');assert.equal(vazio.marca('duimp_padrao'),'vazio');
  // O que vem do DaVinci e não chegou (fora do ar) não é marcado (M-142: o Modelo também); o que o ERP já tem, sim.
  const off=await cadastroM124(z0400M125(),{midias:midiasM126('z0400','z0400')});
  for(const campo of ['modelo','centro_custo','categoria_venda','duimp_padrao'])assert.equal(off.marca(campo),null,campo);
  assert.equal(off.marca('categoria'),'ok');assert.equal(off.marca('tag_envio'),'vazio');assert.equal(off.marca('comprimento'),'vazio');
  // Sem o DaVinci, a cópia da Tabela de Preços do ERP aparece travada e sem marca (a antiga, sem a Validade: vazia).
  const antiga=await cadastroM124(fullProduct(),{midias:midiasM126('dg053.sp','dg053')});
  assert.deepEqual([antiga.caixa('modelo').value,antiga.caixa('modelo').disabled,antiga.marca('modelo'),antiga.caixa('validade').value],['A17 Pro Max',true,null,'']);
  assert.match(antiga.caixa('modelo').title,/Não consegui ler do DaVinci agora/);
});

test('M-125: the mark follows the value at once (fill → gone, empty → back), never blocks Salvar produto nor what saves at once, and fills nothing',async()=>{
  const e=await cadastroM124(z0400M125(),{rules:regrasZ0400M125(),midias:midiasM126('z0400','z0400')});
  const custo=e.caixa('custo');
  e.type(custo,'0,00');assert.equal(e.marca('custo'),'vazio');assert.equal(custo.title,'Obrigatório. Vem do Bling até a troca.');assert.equal(e.cell('custo').querySelector('label').title,'Obrigatório. Vem do Bling até a troca.');
  e.type(custo,'1.000,00');assert.equal(e.marca('custo'),'ok');assert.equal(custo.hasAttribute('title'),false);assert.equal(e.cell('custo').querySelector('label').hasAttribute('title'),false);
  e.type(e.real('comprimento'),'20');assert.equal(e.marca('comprimento'),'ok');assert.equal(e.real('comprimento').hasAttribute('title'),false);assert.equal(e.real('comprimento').closest('[data-p2-medida-real]').hasAttribute('title'),false);
  e.type(e.real('comprimento'),'0');assert.equal(e.marca('comprimento'),'vazio');assert.equal(e.real('comprimento').closest('[data-p2-medida-real]').title,'Obrigatório. Vem do Bling até a troca.');
  e.type(e.real('comprimento'),'');assert.equal(e.marca('comprimento'),'vazio');
  // DUIMP: digitou, some; apagou (sem herdada), volta. Grava como hoje, um campo de cada vez, com outros vazios.
  const duimp=e.caixa('duimp_padrao');
  e.type(duimp,'z0400 pela duimp 9');assert.equal(e.marca('duimp_padrao'),'ok');
  e.change(duimp,'z0400 pela duimp 9');await ticks();
  assert.deepEqual(e.puts().at(-1).body,{duimp_padrao:'z0400 pela duimp 9'});assert.equal(e.marca('duimp_padrao'),'ok');
  e.type(e.caixa('duimp_padrao'),'');assert.equal(e.marca('duimp_padrao'),'vazio');
  // Salvar produto com obrigatórios vazios: vai como hoje, sem trava e sem preencher nada.
  e.type(e.real('comprimento'),'');
  fecharCadastro(e.document,{mexe:true});await ticks();
  assert.deepEqual(e.requests.map(r=>r.kind),['product.update']);
  const data=e.requests[0].payload.data;
  // O Custo voltou ao que era (1.000,00): não vai, como hoje; as medidas apagadas vão vazias.
  assert.equal(data.length_cm,null);assert.equal(data.width_cm,null);assert.equal('cost_price' in data,false);
  assert.ok(!('model' in data)&&!('certificate' in data)&&!('duimp_padrao' in data));
});

test('M-126/M-251: z0400 without a line — Fotos and Embalagem stay off; Fotos salvado (after Embalagem) and Fotos medidas (M-251: the 4th box of Características, no longer on the DIMENSÕES title line) are on with "+ Adicionar" and open the same window by the code',async()=>{
  const e=await cadastroM124(z0400M125(),{rules:regrasZ0400M125(),midias:midiasM126('z0400','z0400'),consulta:{active:true}});
  const d=e.document;
  // Uma chamada ao abrir o produto traz os dois quadros, com o login da pessoa.
  assert.deepEqual(e.calls.filter(c=>c.url.startsWith('/api/produto-midias/')).map(c=>[c.url,c.method,c.credentials]),[['/api/produto-midias/z0400','GET','same-origin']]);
  for(const campo of ['fotos','embalagem']){const b=e.selo(campo);assert.equal(b.disabled,true);assert.equal(b.title,'Produto sem linha na Tabela de Preços');}
  // M-251: a faixa do título DIMENSÕES só com o título; Fotos medidas é a 4ª caixa de Características,
  // com o rótulo e o botão das vizinhas.
  const head=d.querySelector('.product-group[data-grupo=dimensoes]>.product-group-head');
  assert.deepEqual([...head.children].map(c=>c.tagName==='H3'?c.textContent:c.dataset.campo),['DIMENSÕES']);
  const medidas=e.selo('fotos_medidas');
  assert.equal(e.cell('fotos_medidas').querySelector('label').firstChild.textContent,'Fotos medidas');
  assert.equal(medidas.tagName,'BUTTON');assert.equal(medidas.type,'button');assert.equal(medidas.disabled,false);assert.ok(medidas.classList.contains('is-vazio'));assert.equal(medidas.textContent,'+ Adicionar');
  assert.match(medidas.title,/Enviar as primeiras fotos de Fotos medidas\. Vale para o código z0400 em todas as tags\./);
  // Fotos salvado: o terceiro quadro da linha, também em produto que não é salvado. M-251: Fotos medidas, o
  // quarto, igual aos vizinhos.
  const mk=d.querySelector('[data-product-section=characteristics] .product-group[data-grupo=marketing]>.product-group-cells');
  assert.deepEqual([...mk.children].map(c=>[c.dataset.campo,c.querySelector('label').firstChild.textContent,c.querySelector('label').className]),[['fotos','Fotos','p2-midia-cell'],['embalagem','Embalagem','p2-midia-cell'],['fotos_salvado','Fotos salvado','p2-midia-cell'],['fotos_medidas','Fotos medidas','p2-midia-cell']]);
  const salvado=e.selo('fotos_salvado');assert.equal(salvado.tagName,'BUTTON');assert.equal(salvado.textContent,'+ Adicionar');assert.ok(salvado.classList.contains('is-vazio'));
  // Clicar pede à moldura a janela pelo código e pelo quadro (não pela linha); nada vai ao ERP.
  salvado.click();medidas.click();
  assert.deepEqual(e.posted,[[{tipo:'erp-abrir-midias',sku:'z0400',quadro:'salvado'},'http://127.0.0.1:8765'],[{tipo:'erp-abrir-midias',sku:'z0400',quadro:'medidas'},'http://127.0.0.1:8765']]);
  assert.deepEqual(e.requests,[]);
  // O que a janela muda volta: 2 fotos em "Fotos salvado" → "2 fotos"; Fotos medidas continua "+ Adicionar".
  e.from({tipo:'erp-midias-produto-enviando',sku_base:'z0400',quadro:'salvado',ativo:true});
  assert.equal(e.selo('fotos_salvado').textContent,'Enviando…');assert.equal(e.selo('fotos_medidas').textContent,'+ Adicionar');
  e.from({tipo:'erp-midias-produto',sku_base:'z0400',quadro:'salvado',campos:{fotos_path:pastaQuadro('z0400','salvado'),fotos_url:'https://mega.nz/folder/s',fotos_count:2,videos_count:0,midias_contadas_em:'2026-11-28T12:00:00Z',outra:'x'}});
  e.from({tipo:'erp-midias-produto-enviando',sku_base:'z0400',quadro:'salvado',ativo:false});
  assert.equal(e.selo('fotos_salvado').textContent,'2 fotos');assert.ok(e.selo('fotos_salvado').classList.contains('is-ok'));
  assert.equal(e.selo('fotos_salvado').title,'Pasta no MEGA: /Produtos 2/Fotos por produto/z0400/Fotos salvado');
  assert.equal(e.selo('fotos_medidas').textContent,'+ Adicionar');
  // Só da própria moldura (mesmo site e o próprio parent), do mesmo produto e de um quadro que existe.
  e.from({tipo:'erp-midias-produto',sku_base:'z0400',quadro:'medidas',campos:{fotos_path:'/x',fotos_count:9}},{postMessage(){}});
  e.from({tipo:'erp-midias-produto',sku_base:'z0400',quadro:'medidas',campos:{fotos_path:'/x',fotos_count:9}},e.parent,'https://outro.test');
  e.from({tipo:'erp-midias-produto',sku_base:'dg115',quadro:'medidas',campos:{fotos_path:'/x',fotos_count:9}});
  e.from({tipo:'erp-midias-produto',sku_base:'z0400',quadro:'fotos',campos:{fotos_path:'/x',fotos_count:9}});
  assert.equal(e.selo('fotos_medidas').textContent,'+ Adicionar');
  // Os quadros Fotos e Embalagem não ouvem estas mensagens.
  assert.equal(e.selo('fotos').disabled,true);
});

test('M-126: the selos follow the Fotos rule (Ver pasta, Pasta vazia, fotos and vídeos); without permission "—"; outside the frame a link; dg115.ci and dg115.sp share them; the 3 group titles in one 34px strip',async()=>{
  const cheio=midiasM126('dg115.ci','dg115',{medidas:{fotos_path:pastaQuadro('dg115','medidas'),fotos_url:'https://mega.nz/folder/m',fotos_count:3,videos_count:1},salvado:{fotos_path:pastaQuadro('dg115','salvado'),fotos_url:'https://mega.nz/folder/s',fotos_count:null,videos_count:null}});
  const e=await cadastroM124(dg115M125(),{rules:regrasDg115M125(),midias:cheio});
  assert.equal(e.selo('fotos_medidas').textContent,'3 fotos1 vídeo');assert.equal(e.selo('fotos_salvado').textContent,'Ver pasta');
  assert.ok(e.selo('fotos_salvado').classList.contains('is-ver'));
  e.from({tipo:'erp-midias-produto',sku_base:'dg115',quadro:'salvado',campos:{fotos_count:0,videos_count:0}});
  assert.equal(e.selo('fotos_salvado').textContent,'Pasta vazia');assert.ok(e.selo('fotos_salvado').classList.contains('is-ambar'));
  // dg115.sp lê os mesmos (o servidor responde pelo código sem a tag).
  const sp=await cadastroM124(dg115M125({sku:'dg115.sp'}),{rules:regrasDg115M125(),midias:{...cheio,sku:'dg115.sp'}});
  assert.equal(sp.calls.find(c=>c.url.startsWith('/api/produto-midias/')).url,'/api/produto-midias/dg115.sp');assert.equal(sp.selo('fotos_medidas').textContent,'3 fotos1 vídeo');
  sp.selo('fotos_medidas').click();assert.deepEqual(sp.posted.at(-1)[0],{tipo:'erp-abrir-midias',sku:'dg115.sp',quadro:'medidas'});
  // Quem só vê: sem pasta = "—" (sem clique); com pasta, abre para ver.
  const viewer=await cadastroM124(dg115M125(),{rules:regrasDg115M125(),midias:midiasM126('dg115.ci','dg115',{pode_editar:false,medidas:{fotos_path:pastaQuadro('dg115','medidas'),fotos_url:'https://mega.nz/folder/m',fotos_count:1,videos_count:0}})});
  assert.equal(viewer.selo('fotos_salvado').textContent,'—');assert.equal(viewer.selo('fotos_salvado').tagName,'SPAN');
  assert.equal(viewer.selo('fotos_medidas').textContent,'1 foto');assert.equal(viewer.selo('fotos_medidas').tagName,'BUTTON');
  // Sem permissão de ver (403) ou sem resposta do DaVinci: "—" nos dois.
  for(const status of [403,503]){const x=await cadastroM124(dg115M125(),{rules:regrasDg115M125(),midias:cheio,midiasStatus:status});for(const c of ['fotos_medidas','fotos_salvado'])assert.equal(x.selo(c).textContent,'—',`${status} ${c}`);}
  // Fora da moldura (o ERP direto em /erp): link para a pasta (https) ou "—"; nada é pedido à moldura.
  const alone=await cadastroM124(dg115M125(),{rules:regrasDg115M125(),midias:cheio,embedded:false});
  const link=alone.selo('fotos_medidas');assert.equal(link.tagName,'A');assert.equal(link.getAttribute('href'),'https://mega.nz/folder/m');assert.equal(link.target,'_blank');assert.match(link.rel,/noopener/);
  assert.equal(alone.selo('fotos_salvado').tagName,'A');
  const semPasta=await cadastroM124(dg115M125(),{rules:regrasDg115M125(),midias:midiasM126('dg115.ci','dg115'),embedded:false});
  assert.equal(semPasta.selo('fotos_medidas').textContent,'—');link.click();assert.equal(alone.posted.length,0);
  const ruim=await cadastroM124(dg115M125(),{rules:regrasDg115M125(),midias:midiasM126('dg115.ci','dg115',{medidas:{fotos_path:'/p',fotos_url:'javascript:alert(1)',fotos_count:1,videos_count:0}}),embedded:false});
  assert.equal(ruim.selo('fotos_medidas').textContent,'—');
  // Os títulos de grupo na mesma faixa de 34px, com o traço embaixo e 8px depois.
  withRealCss(e.document);
  const faixas=[...e.document.querySelectorAll('.product-head .product-group-head')];
  assert.deepEqual(faixas.map(f=>f.querySelector('h3').textContent),['DESCRIÇÃO','DIMENSÕES','CERTIFICADO','VENDA']);
  for(const f of faixas){const s=e.w.getComputedStyle(f);assert.deepEqual([s.height,s.display,s.alignItems,s.borderBottomWidth,s.borderBottomColor,s.marginBottom],['34px','flex','flex-end','0.75px','rgb(229, 231, 235)','8px']);}
  // M-251: o rótulo e o botão de Fotos medidas iguais aos de Fotos salvado (p2-midia-cell).
  const estilo=campo=>{const r=e.w.getComputedStyle(e.cell(campo).querySelector('label'));return [r.display,r.gap,r.fontSize,r.fontWeight,r.gridTemplateRows];};
  assert.deepEqual(estilo('fotos_medidas'),estilo('fotos_salvado'));
  assert.deepEqual(estilo('fotos_medidas').slice(0,4),['grid','4px','11px','600']);
  assert.equal(e.w.getComputedStyle(e.selo('fotos_medidas')).height,'28px');
});

// M-142 (28/11/2026): Modelo digitável e Certificado escolhido no cadastro (também sem linha). O DaVinci
// de mentira faz o que o servidor faz (services/produto_certificado): o certificado pela família do
// código — a coluna SKU da Certificações (ligacoes) > o "nenhum" (desmarcado aqui) > o gravado na linha
// (linhaCert) — e o Modelo que vale: o do certificado com NÚMERO e modelo (travado) > o digitado > o da
// linha (linhaModelo). M-210 item 5 (01/12/2026): sem certificado, o "Modelo do certificado" vem vazio
// (o digitado continua guardado e volta quando um certificado entra). Certificações de mentira só aqui:
// nada vai a banco nenhum.
const certsM142=[
  {id:'F-USM003',produto:'smartphone 4G',modelo:'USM003',certificado:'anatel',numero:'07197-26-18234',fim:'2028-07-30',garantia_meses:null},
  {id:'F-A17',produto:'bateria a17',modelo:null,certificado:'anatel',numero:null,fim:null,garantia_meses:null},
  {id:'F-UFF',produto:'fone com fio',modelo:'UFF001',certificado:'isento',numero:null,fim:null,garantia_meses:null},
  {id:'F-MB20',produto:'mala de bordo',modelo:'MB-20',certificado:'inmetro',numero:'012345/2026',fim:'2027-03-31',garantia_meses:12},
];
const TIPOS_M142={anatel:'Anatel',inmetro:'Inmetro',anvisa:'Anvisa',isento:'Isento'};
function certOutM142(c){
  const tipo=TIPOS_M142[c.certificado]||c.certificado||null,fim=tipo==='Isento'?'Isento':c.numero?`${tipo} ${c.numero}`:`${tipo} (sem número)`;
  return {id:c.id,rotulo:`${c.produto||'sem produto'} — ${c.modelo||'sem modelo'} — ${fim}`,tipo,numero:c.numero,validade:c.fim?c.fim.split('-').reverse().join('/'):null,fim:c.fim,modelo:c.modelo,produto:c.produto,garantia_meses:c.garantia_meses};
}
const notaM142=f=>`Escolha uma das certificações de Importação › Certificações. Vale para todos os produtos cujo código começa por ${f} (todas as tags e os kits).`;
async function certEditor(product,{rules,ligacoes={},nenhum=[],linhaCert=null,linhaModelo=null,consulta,status=200}={}){
  const ctx=await setup({products:[product],categories:categoriasM73,...(consulta?{consulta}:{})});
  const w=ctx.dom.window,calls=[];w.HTMLElement.prototype.scrollIntoView=()=>{};
  const data=JSON.parse(JSON.stringify(rules)),plain=w.fetch;
  const srv={ligacoes:{...ligacoes},nenhum:new Set(nenhum),linhaCert,linhaModelo,recusa:null};
  const reply=(st,body)=>({ok:st<400,status:st,json:async()=>JSON.parse(JSON.stringify(body??null))});
  const estado=()=>{
    const f=familiaM142(data.sku),kit=String(data.sku).includes('+');
    let c=null,origem=null;
    if(srv.ligacoes[f]){c=certsM142.find(x=>x.id===srv.ligacoes[f]);origem='coluna_sku';}
    else if(srv.nenhum.has(f))origem='nenhum';
    else if(srv.linhaCert){c=certsM142.find(x=>x.id===srv.linhaCert);origem='linha';}
    const travado=!!(c&&c.numero&&c.modelo);
    const modelo=!c?[null,null]:travado?[c.modelo,'certificado']:data.modelo?[data.modelo,'digitado']:srv.linhaModelo?[srv.linhaModelo,'linha']:[null,null];
    return {f,kit,c,out:c?certOutM142(c):null,origem,travado,modelo};
  };
  const resposta=()=>{const e=estado();return comoServidorM142({...data,modelo:data.modelo??null,modelo_efetivo:e.modelo[0],modelo_origem:e.modelo[1],modelo_travado:e.travado,certificado:certDoProduto(e.f,e.origem,e.out,e.kit)});};
  w.fetch=async(url,options={})=>{
    url=String(url);const path=url.split('?')[0],method=options.method||'GET',body=options.body?JSON.parse(options.body):undefined;
    if(path==='/api/produto-regras/lista')return reply(404,{});
    if(!['/api/produto-regras/','/api/produto-midias/','/api/pricing/mega/products/'].some(p=>path.startsWith(p)))return plain(url,options);
    calls.push({url,path,method,body,credentials:options.credentials});
    if(!path.startsWith('/api/produto-regras/'))return reply(404,{});
    if(status>=400)return reply(status,{});
    if(path.endsWith('/certificacoes')){
      const e=estado(),opcoes=certsM142.map(certOutM142).sort((a,b)=>a.rotulo.localeCompare(b.rotulo,'pt-BR',{sensitivity:'base'}));
      return reply(200,{sku:data.sku,familia:e.f,marcado:e.c?.id||null,origem:e.origem,kit:e.kit,dica_kit:e.kit?`herdado do ${e.f}; mude no produto`:null,nota:notaM142(e.f),opcoes,pode_editar:!!data.pode_editar&&!e.kit});
    }
    if(method==='PUT'){
      if('certificado_id' in body){
        const e=estado(),id=body.certificado_id||null;
        if(e.kit)return reply(409,{detail:{code:'certificado_do_kit',message:`Certificado herdado do ${e.f}; mude no produto.`}});
        if(srv.recusa)return reply(srv.recusa.status,srv.recusa.body);
        if(id&&!certsM142.some(c=>c.id===id))return reply(400,{detail:{code:'certificado_invalido',message:'Certificação não encontrada: ela pode ter sido excluída em Importação › Certificações. Feche e abra o produto de novo.'}});
        if(id){srv.ligacoes[e.f]=id;srv.nenhum.delete(e.f);}else{delete srv.ligacoes[e.f];srv.nenhum.add(e.f);}
      }
      if('modelo' in body){
        const v=typeof body.modelo==='string'?body.modelo.trim()||null:body.modelo,e=estado();
        if(v!==null&&typeof v!=='string')return reply(400,{detail:{code:'modelo_invalido',message:'O modelo é um texto (ex.: M3-24).'}});
        if(v&&v.length>120)return reply(400,{detail:{code:'modelo_invalido',message:'O modelo cabe em até 120 letras.'}});
        if(e.travado&&v!==(data.modelo??null))return reply(409,{detail:{code:'modelo_do_certificado',message:`O modelo vem do certificado (${e.out.rotulo}) e trava: para digitar, tire o certificado.`}});
        data.modelo=v;
      }
    }
    return reply(200,resposta());
  };
  ctx.document.querySelector('nav [data-page=products]').click();ctx.document.querySelector(`[data-edit-product="${product.sku}"]`).click();
  await ticks();
  const d=ctx.document,cell=campo=>d.querySelector(`[data-campo=${campo}]`),caixa=campo=>cell(campo).querySelector('input,[data-p2-menu]');
  const abrir=async campo=>{caixa(campo).click();await ticks();return cell(campo).querySelector('[data-p2-menu-box]');};
  const opcoes=campo=>[...cell(campo).querySelectorAll('[data-p2-menu-opcao]')].map(i=>[i.closest('label').textContent,i.checked]);
  const marcar=async(campo,valor)=>{const i=[...cell(campo).querySelectorAll('[data-p2-menu-opcao]')].find(i=>i.closest('label').textContent===valor);assert.ok(i,`opção ${valor}`);i.click();await ticks(10);};
  const change=async(el,value)=>{el.value=value;el.dispatchEvent(new w.Event('change',{bubbles:true}));await ticks();};
  const type=(el,value)=>{el.value=value;el.dispatchEvent(new w.Event('input',{bubbles:true}));};
  const valores=()=>['modelo','certificado','numero','validade'].map(c=>caixa(c).value??caixa(c).textContent).map((v,i)=>i===1?caixa('certificado').textContent:v);
  return {...ctx,w,calls,data,srv,cell,caixa,abrir,opcoes,marcar,change,type,valores,modelo:()=>caixa('modelo'),notice:()=>d.getElementById('notice').textContent,puts:()=>calls.filter(c=>c.method==='PUT')};
}
// O exemplo da M-141/M-142: z2813.mala, sem linha na Tabela de Preços (herda o centro Celular).
const z2813=(extra={})=>dg115({sku:'z2813.mala',name:'Mala Chanfrada M3 tamanho 24 - Prata AVULSO SALVADO',cost_price:'130.0000',...extra});
const regrasZ2813=(extra={})=>regrasDg115({sku:'z2813.mala',sku_base:'z2813',...extra});

// M-211 (01/12/2026): o Modelo vira "Modelo do certificado" — digitável só com certificado (aqui, o
// F-A17, sem número); sem certificado, vazio e travado (o teste da M-211 logo abaixo).
test('M-142/M-211: z2813.mala (no line) with a certificate without number — Modelo do certificado is typable, also in modo Consulta; it saves on leaving the box only when changed, blank erases what was typed, a refusal puts it back, and Salvar produto never sends it',async()=>{
  const e=await certEditor(z2813(),{rules:regrasZ2813(),ligacoes:{z2813:'F-A17'},consulta:{active:true}});
  const d=e.document;
  assert.ok(d.querySelector('#product-edit-form.read-only'));
  assert.equal(e.cell('modelo').querySelector('label').firstChild.textContent,'Modelo do certificado *');
  assert.equal(e.modelo().getAttribute('aria-label'),'Modelo do certificado');
  const m=e.modelo();
  assert.deepEqual([m.value,m.disabled,m.readOnly,m.name,m.maxLength,m.getAttribute('data-p2-obrigatorio')],['',false,false,'',120,'vazio']);
  const dica='Vale para o código z2813 em todas as tags.\nObrigatório. Digite o modelo; com um certificado com número, o modelo vem dele e trava.';
  assert.equal(m.title,dica);assert.equal(e.cell('modelo').querySelector('label').title,dica);
  // Branca e digitável no modo Consulta (vence a trava geral do formulário), como a DUIMP padrão.
  withRealCss(d);const css=e.w.getComputedStyle(m);
  assert.deepEqual([css.pointerEvents,css.backgroundColor],['auto','rgb(255, 255, 255)']);
  // Digitando, a marca acompanha (preencheu, some).
  e.type(m,'M3-24');assert.equal(m.getAttribute('data-p2-obrigatorio'),'ok');assert.equal(e.cell('modelo').querySelector('label').hasAttribute('title'),false);
  // Ao sair da caixa: grava SÓ o Modelo, sem os espaços das pontas, na hora, no DaVinci.
  await e.change(m,'  M3-24  ');
  assert.deepEqual(e.puts().map(c=>[c.url,c.body,c.credentials]),[['/api/produto-regras/z2813.mala?categoria=Celular',{modelo:'M3-24'},'same-origin']]);
  assert.equal(e.modelo().value,'M3-24');assert.equal(e.notice(),'Modelo de z2813: M3-24.');
  assert.equal(e.modelo().title,'Digitado para este produto. Vale para o código z2813 em todas as tags. Em branco apaga o digitado (volta o da linha da Tabela de Preços, se ela tiver).');
  // O mesmo valor não grava de novo.
  await e.change(e.modelo(),'M3-24');assert.equal(e.puts().length,1);
  // O DaVinci recusa (mais de 120 letras): a caixa volta ao anterior e a tela diz o motivo.
  await e.change(e.modelo(),'x'.repeat(121));
  assert.equal(e.modelo().value,'M3-24');assert.equal(e.notice(),'O modelo cabe em até 120 letras.');assert.ok(d.getElementById('notice').classList.contains('error'));
  // Esc volta ao gravado sem chamar o DaVinci; Enter sai da caixa sem enviar o formulário do produto.
  const antes=e.puts().length;e.modelo().value='outro';
  e.modelo().dispatchEvent(new e.w.KeyboardEvent('keydown',{key:'Escape',bubbles:true,cancelable:true}));
  assert.equal(e.modelo().value,'M3-24');assert.equal(e.puts().length,antes);
  const enter=new e.w.KeyboardEvent('keydown',{key:'Enter',bubbles:true,cancelable:true});e.modelo().dispatchEvent(enter);assert.equal(enter.defaultPrevented,true);
  // Em branco apaga o digitado (sem linha: fica vazio e a marca volta).
  await e.change(e.modelo(),'');
  assert.deepEqual(e.puts().at(-1).body,{modelo:null});assert.equal(e.modelo().value,'');assert.equal(e.modelo().getAttribute('data-p2-obrigatorio'),'vazio');
  assert.equal(e.notice(),'Modelo digitado de z2813 apagado.');
  assert.deepEqual(e.requests,[],'nada vai ao ERP');assert.equal(mudouM362(e),false,'o Modelo grava à parte: o cadastro não fica "sujo"');
  // Fora do modo Consulta: o "Salvar produto" não leva o Modelo (nem o model da Tabela de Preços).
  const f=await certEditor(z2813(),{rules:regrasZ2813(),ligacoes:{z2813:'F-A17'}});
  await f.change(f.modelo(),'M3-24');
  fecharCadastro(f.document,{mexe:true});await ticks();
  assert.deepEqual(f.requests.map(r=>r.kind),['product.update']);
  for(const k of ['modelo','model','certificado','certificado_id','certificate'])assert.equal(k in f.requests[0].payload.data,false,k);
});

test('M-142: dg115.ci opens with USM003, Anatel 07197-26-18234 and 30/07/2028, locked; Certificado shows only the type, without arrow; Número and Validade only read; none of the three is required',async()=>{
  const e=await certEditor(dg115M125(),{rules:regrasDg115M125Base(),ligacoes:{dg115:'F-USM003'},linhaModelo:'A17 Pro Max'});
  assert.deepEqual(e.valores(),['USM003','Anatel','07197-26-18234','30/07/2028']);
  assert.deepEqual(['certificado','modelo','numero','validade'].map(c=>e.cell(c).querySelector('label').firstChild.textContent),['Certificado','Modelo do certificado *','Número','Validade']);
  for(const c of ['modelo','numero','validade'])assert.equal(e.caixa(c).disabled,true,c);
  assert.equal(e.modelo().title,'Vem do certificado (smartphone 4G — USM003 — Anatel 07197-26-18234): com número, o modelo é o dele e trava. Para digitar, tire o certificado.');
  assert.equal(e.modelo().getAttribute('data-p2-obrigatorio'),'ok');
  const box=e.caixa('certificado');
  assert.ok(box.classList.contains('p2-menu-caixa'));assert.equal(box.type,'button');assert.equal(box.name,'');assert.equal(box.disabled,false);
  assert.equal(box.querySelector('svg'),null,'sem a seta, como a Cor');
  assert.equal(box.title,'smartphone 4G — USM003 — Anatel 07197-26-18234\nLigada ao código dg115 em Importação › Certificações (vale para todas as tags e os kits).');
  for(const c of ['certificado','numero','validade']){assert.equal(e.cell(c).querySelector('[data-p2-obrigatorio]'),null,c);assert.doesNotMatch(e.caixa(c).title,/Obrigatório/,c);}
  assert.match(e.caixa('numero').title,/Da certificação smartphone 4G — USM003 — Anatel 07197-26-18234/);
  // Travado: sair da caixa não grava (a caixa nem recebe digitação).
  await e.change(e.modelo(),'outro');assert.equal(e.puts().length,0);
});

test('M-142/M-211: the Certificado menu lists every certification A–Z, one per line, in a 480px menu with the note; checking saves at once by the family, another moves it, unchecking leaves the code without one; Modelo do certificado, Número and Validade follow and the typed Modelo comes back with a certificate',async()=>{
  // M-211: sem certificado, o Modelo do certificado abre vazio e travado (o digitado M3-24 fica guardado no DaVinci).
  const e=await certEditor(z2813(),{rules:regrasZ2813({modelo:'M3-24'})});
  assert.deepEqual([e.modelo().value,e.modelo().disabled,e.modelo().title],['',true,'Sem certificado: vazio.']);
  const menu=await e.abrir('certificado');
  const lidas=e.calls.filter(c=>c.path.endsWith('/certificacoes'));
  assert.deepEqual(lidas.map(c=>[c.url,c.method,c.credentials]),[['/api/produto-regras/z2813.mala/certificacoes?categoria=Celular','GET','same-origin']]);
  assert.equal(menu.getAttribute('role'),'dialog');assert.equal(menu.getAttribute('aria-label'),'Certificado');
  assert.equal(menu.querySelector('.p2-menu-nota').textContent,notaM142('z2813'));
  assert.deepEqual(e.opcoes('certificado'),[['bateria a17 — sem modelo — Anatel (sem número)',false],['fone com fio — UFF001 — Isento',false],['mala de bordo — MB-20 — Inmetro 012345/2026',false],['smartphone 4G — USM003 — Anatel 07197-26-18234',false]]);
  assert.equal(menu.querySelectorAll('label.p2-menu-linha>input[type=checkbox]').length,4);
  assert.equal(menu.querySelector('label.p2-menu-linha').title,'bateria a17 — sem modelo — Anatel (sem número)');
  withRealCss(e.document);const css=e.w.getComputedStyle(menu),linha=e.w.getComputedStyle(menu.querySelector('.p2-menu-linha>span'));
  assert.deepEqual([css.width,css.maxHeight,css.overflow],['480px','320px','auto']);assert.equal(linha.whiteSpace,'nowrap');
  // Certificação sem número: só o tipo na caixa; Número e Validade vazios; o Modelo digitado volta, livre.
  await e.marcar('certificado','bateria a17 — sem modelo — Anatel (sem número)');
  assert.deepEqual(e.puts().at(-1).body,{certificado_id:'F-A17'});assert.equal(e.puts().at(-1).url,'/api/produto-regras/z2813.mala?categoria=Celular');
  assert.equal(e.document.querySelector('[data-p2-menu-box]'),null,'o menu fecha depois de gravar');
  assert.deepEqual(e.valores(),['M3-24','Anatel','','']);assert.equal(e.modelo().disabled,false);
  assert.equal(e.cell('modelo').querySelector('label').firstChild.textContent,'Modelo do certificado *');
  assert.equal(e.notice(),'Certificado de z2813: bateria a17 — sem modelo — Anatel (sem número).');
  assert.equal(e.srv.ligacoes.z2813,'F-A17');
  // Marcar outra troca (move o código; uma por família). Com número e modelo: o Modelo vem dela e trava.
  await e.abrir('certificado');assert.deepEqual(e.opcoes('certificado').filter(([,on])=>on),[['bateria a17 — sem modelo — Anatel (sem número)',true]]);
  await e.marcar('certificado','mala de bordo — MB-20 — Inmetro 012345/2026');
  assert.deepEqual(e.puts().at(-1).body,{certificado_id:'F-MB20'});
  assert.deepEqual(e.valores(),['MB-20','Inmetro','012345/2026','31/03/2027']);assert.equal(e.modelo().disabled,true);
  assert.equal(e.notice(),'Certificado de z2813: mala de bordo — MB-20 — Inmetro 012345/2026. A garantia dela (12 meses) passa aos produtos da Tabela de Preços deste código.');
  // Desmarcar a marcada: o código fica sem certificado ("nenhum") e, M-211, o Modelo do certificado fica
  // vazio e travado, sem " *" e sem marca (o digitado continua guardado).
  await e.abrir('certificado');await e.marcar('certificado','mala de bordo — MB-20 — Inmetro 012345/2026');
  assert.deepEqual(e.puts().at(-1).body,{certificado_id:null});
  assert.deepEqual(e.valores(),['','—','','']);assert.equal(e.modelo().disabled,true);assert.ok(e.caixa('certificado').classList.contains('is-vazio'));
  assert.deepEqual([e.cell('modelo').querySelector('label').firstChild.textContent,e.modelo().hasAttribute('data-p2-obrigatorio'),e.modelo().title],['Modelo do certificado',false,'Sem certificado: vazio.']);
  assert.equal(e.data.modelo,'M3-24');
  assert.equal(e.notice(),'z2813 ficou sem certificado.');assert.ok(e.srv.nenhum.has('z2813'));
  assert.match(e.caixa('certificado').title,/Sem certificado: desmarcado para o código z2813/);
  // Travado: sair da caixa não grava.
  const antes=e.puts().length;await e.change(e.modelo(),'outro');assert.equal(e.puts().length,antes);
  // Um certificado sem número de novo: o digitado volta, livre.
  await e.abrir('certificado');await e.marcar('certificado','bateria a17 — sem modelo — Anatel (sem número)');
  assert.deepEqual(e.valores(),['M3-24','Anatel','','']);assert.equal(e.modelo().disabled,false);
  // Lido de novo a cada abertura; nada passou pelo ERP nem deixou o cadastro "sujo".
  await e.abrir('certificado');assert.equal(e.calls.filter(c=>c.path.endsWith('/certificacoes')).length,5);
  assert.deepEqual(e.requests,[]);assert.equal(mudouM362(e),false);
});

test('M-142: a certificate stored on the line opens checked and unchecking it leaves no certificate; a kit is locked ("herdado do dg019; mude no produto"); who is not admin sees it locked; a refusal puts it back; without the DaVinci the ERP copy shows, locked',async()=>{
  // Sem escolha feita: vale o da linha, que abre marcado.
  const e=await certEditor(dg115M125(),{rules:regrasDg115M125Base(),linhaCert:'F-USM003',linhaModelo:'A17 Pro Max'});
  assert.deepEqual(e.valores(),['USM003','Anatel','07197-26-18234','30/07/2028']);
  assert.match(e.caixa('certificado').title,/A gravada na linha da Tabela de Preços \(nada escolhido para o código dg115\)\./);
  await e.abrir('certificado');assert.deepEqual(e.opcoes('certificado').filter(([,on])=>on),[['smartphone 4G — USM003 — Anatel 07197-26-18234',true]]);
  // Desmarcar: sem certificado mesmo com o da linha; M-211: o Modelo do certificado fica vazio e travado
  // (nunca o modelo da linha).
  await e.marcar('certificado','smartphone 4G — USM003 — Anatel 07197-26-18234');
  assert.deepEqual(e.puts().at(-1).body,{certificado_id:null});
  assert.deepEqual(e.valores(),['','—','','']);assert.equal(e.modelo().disabled,true);assert.equal(e.modelo().title,'Sem certificado: vazio.');
  // Com um certificado sem número, o Modelo do certificado cai no da linha, livre, como antes.
  await e.abrir('certificado');await e.marcar('certificado','bateria a17 — sem modelo — Anatel (sem número)');
  assert.deepEqual(e.valores(),['A17 Pro Max','Anatel','','']);assert.equal(e.modelo().disabled,false);
  assert.equal(e.modelo().title,'O da linha da Tabela de Preços (nada digitado). Digitado, vale para o código dg115 em todas as tags.');
  // Apagar o Modelo que vem da linha, sem nada digitado: não há o que apagar (continua o da linha).
  const antes=e.puts().length;await e.change(e.modelo(),'');
  assert.equal(e.puts().length,antes);assert.equal(e.modelo().value,'A17 Pro Max');
  assert.equal(e.notice(),'Modelo de dg115: nada digitado; vale o da linha da Tabela de Preços (A17 Pro Max).');
  // O DaVinci recusa: a caixa volta ao que era e a tela mostra o motivo.
  e.srv.recusa={status:400,body:{detail:{code:'certificado_invalido',message:'Certificação não encontrada: ela pode ter sido excluída em Importação › Certificações. Feche e abra o produto de novo.'}}};
  await e.abrir('certificado');await e.marcar('certificado','fone com fio — UFF001 — Isento');
  assert.equal(e.caixa('certificado').textContent,'Anatel');assert.equal(e.notice(),'Certificação não encontrada: ela pode ter sido excluída em Importação › Certificações. Feche e abra o produto de novo.');
  assert.ok(e.document.getElementById('notice').classList.contains('error'));
  // Kit (código com "+"): o da primeira peça, travado, com a dica.
  const k=await certEditor(kitUranyx(),{rules:regrasUranyx(),ligacoes:{dg019:'F-USM003'}});
  assert.equal(k.caixa('certificado').textContent,'Anatel');assert.equal(k.caixa('certificado').disabled,true);
  assert.match(k.caixa('certificado').title,/\nherdado do dg019; mude no produto$/);
  k.caixa('certificado').click();await ticks();
  assert.equal(k.document.querySelector('[data-p2-menu-box]'),null);assert.equal(k.calls.filter(c=>c.path.endsWith('/certificacoes')).length,0);
  // Quem não é administrador: Modelo e Certificado travados, com a dica.
  const v=await certEditor(z2813(),{rules:regrasZ2813({pode_editar:false}),ligacoes:{z2813:'F-A17'}});
  assert.equal(v.caixa('certificado').disabled,true);assert.match(v.caixa('certificado').title,/Só o administrador altera\./);
  assert.equal(v.modelo().disabled,true);assert.match(v.modelo().title,/Só o administrador altera\./);
  await v.change(v.modelo(),'M3-24');assert.equal(v.puts().length,0);
  // Sem resposta do DaVinci: o que a cópia da Tabela de Preços do ERP tem, travado, sem marca.
  const off=await certEditor(dg115M125(),{rules:regrasDg115M125Base(),status:502});
  assert.deepEqual(off.valores(),['USM003','Anatel','25081-26-18234','20/02/2028']);
  assert.equal(off.caixa('certificado').disabled,true);assert.match(off.caixa('certificado').title,/Não consegui ler do DaVinci/);
  assert.equal(off.modelo().disabled,true);assert.equal(off.modelo().hasAttribute('data-p2-obrigatorio'),false);
});

test('M-142: a product without a line whose family has a certificate (price_table only with the certificate, pricing_id "") keeps Fotos and Embalagem off, "Produto sem linha"',async()=>{
  const soCertificado={line:null,line_name:null,pricing_id:'',department:'',ean:'',certificate:'Anatel',certificate_number:'07197-26-18234',certificate_valid_until:'30/07/2028',model:'USM003',warranty_months:null,priority:'',photos_url:'',packaging_url:''};
  const e=await mediaEditor(fullProduct({sku:'z2813.mala',price_table:soCertificado}),{media:mediaRow});
  for(const campo of ['fotos','embalagem']){const b=e.selo(campo);assert.equal(b.tagName,'BUTTON');assert.equal(b.disabled,true);assert.equal(b.title,'Produto sem linha na Tabela de Preços');assert.equal(b.textContent,'+ Adicionar');}
  assert.deepEqual(e.asked,[],'não pede as fotos de linha nenhuma');
});

// M-211 (01/12/2026): o cadastro do produto com "Composição" e "Produto modelo" entre Nome e Cor e o
// "Modelo do certificado" depois de Certificado. Os cadastros de mentira são os da carga da M-208 (os 8
// kits no centro Celular e os 16 modelos no centro Mala), dados NA ORDEM ERRADA de propósito: a tela é
// que garante a ordem A–Z com o número na ordem. Os exemplos reais do pedido: b019.12.24 (Mala, sem
// certificado) e dg002.pi+a001.pi (Celular, Anatel).
const kitsM208=[['K8','Kit 8','+a003+a019+a020'],['K1','Kit 1','+a001'],['K4','Kit 4','+a003+a004'],['K2','Kit 2','+a003'],['K7','Kit 7','+a020'],['K3','Kit 3','+a004'],['K6','Kit 6','+a003+a019'],['K5','Kit 5','+a004+a019']].map(([id,nome,estrutura])=>({id,nome,centro_custo_id:'CEL',centro_custo:'Celular',estrutura}));
const MODELOS_M208=['M1 Listrada','M2 Lisa','M3 Chanfrada','M4 Losangulo','M5 Mista','M6 Sorriso','ME1 Executivo','ME2 Executivo','P1 Brilho Listrada','P2 Arco','P3 Fashion','P4 Escudo','P5 Seta','P6 Minecraft','P7 Onda','P8 Sinal'];
const modelosM208=[...MODELOS_M208].reverse().map(nome=>({id:'MD-'+nome.split(' ')[0],nome,centro_custo_id:'MAL',centro_custo:'Mala',estrutura:null}));
const b019=(extra={})=>fullProduct({sku:'b019.12.24',name:'Kit Malas Listrada M1 tamanho 12.24',cost_price:'181.0000',category:{version:1,id:'c1',path:[{name:'Malas'}]},price_table:{line:'b019',line_name:'Kit Malas Listrada M1',department:'Mala',pricing_id:'LB19',ean:'',certificate:'',certificate_number:'',certificate_valid_until:'',model:'ABS',warranty_months:3,priority:'',photos_url:'',packaging_url:''},...extra});
const regrasB019=(extra={})=>regrasM124({sku:'b019.12.24',sku_base:'b019.12.24',centro_custo_id:null,centro_custo:null,centro_custo_herdado:{id:'MAL',nome:'Mala'},centro_custo_origem:'do departamento da linha da Tabela de Preços',linha:null,_produto_modelo:'MD-M1',...extra});
const certUSM001={id:'F-USM001',rotulo:'smartphone 4G — USM001 — Anatel 01234-25-18234',tipo:'Anatel',numero:'01234-25-18234',validade:'30/07/2028',fim:'2028-07-30',modelo:'USM001',produto:'smartphone 4G',garantia_meses:null};
const dg002kit=(extra={})=>fullProduct({sku:'dg002.pi+a001.pi',name:'Uranyx A15 + Fone',kind:'kit',cost_price:'420.0000',category:{version:1,id:'c2',path:[{name:'Celular Kit'}]},price_table:null,components:[{sku:'dg002.pi',quantity:'1.000'},{sku:'a001.pi',quantity:'1.000'}],structure:{version:1,mode:'virtual',components:[{sku:'dg002.pi',quantity:'1.000'},{sku:'a001.pi',quantity:'1.000'}],expanded:[]},...extra});
const regrasDg002=(extra={})=>regrasM124({sku:'dg002.pi+a001.pi',sku_base:'dg002+a001',centro_custo_id:null,centro_custo:null,centro_custo_herdado:{id:'CEL',nome:'Celular'},centro_custo_origem:'da categoria Celular Kit',linha:null,modelo_efetivo:'USM001',modelo_origem:'certificado',modelo_travado:true,certificado:certDoProduto('dg002','coluna_sku',certUSM001,true),...extra});
const porCentroM211=e=>({
  linhas:campo=>[...e.cell(campo).querySelectorAll('.p2-menu-linha')].map(l=>[l.querySelector('span').textContent,l.querySelector('.p2-menu-estrutura')?.textContent??null,l.querySelector('input').checked]),
  notas:campo=>[...e.cell(campo).querySelectorAll('.p2-menu-nota')].map(p=>p.textContent),
  clicar:async(campo,nome)=>{const l=[...e.cell(campo).querySelectorAll('.p2-menu-linha')].find(l=>l.querySelector('span').textContent===nome);assert.ok(l,`opção ${nome}`);l.querySelector('input').click();await ticks(10);},
  lidas:campo=>e.mine(`/api/produto-cadastros/${campo==='composicao'?'composicoes':'modelos'}`),
});

test('M-211: row 1 is Nome (3 columns) | Composição | Produto modelo | Cor | Formato | Código | Situação; CERTIFICADO is EAN | Certificado | Modelo do certificado | …; the real examples b019.12.24 and dg002.pi+a001.pi',async()=>{
  // b019.12.24 (Mala, sem certificado): Composição "—"; Produto modelo "M1 Listrada"; Modelo do
  // certificado vazio e travado, sem asterisco.
  const b=await menusEditor(b019(),{rules:regrasB019(),composicoes:kitsM208,modelos:modelosM208});
  const d=b.document;
  // M-251: + Produto modelo fabricante entre Produto modelo e Cor.
  assert.deepEqual(linha1(d),['nome','composicao','produto_modelo','produto_modelo_fabricante','cor','formato','codigo','situacao']);
  assert.deepEqual([...d.querySelectorAll('.product-group[data-grupo=certificado] .product-group-cells>[data-campo]')].map(c=>c.dataset.campo),['ean','certificado','modelo','numero','validade','garantia']);
  assert.deepEqual(['composicao','produto_modelo'].map(c=>b.cell(c).querySelector('label.p2-menu-cell').firstChild.textContent),['Composição','Produto modelo']);
  for(const c of ['composicao','produto_modelo']){
    const box=b.caixa(c);assert.ok(b.cell(c).classList.contains('product-head-cell'));
    assert.ok(box.classList.contains('p2-menu-caixa'));assert.equal(box.type,'button');assert.equal(box.name,'');assert.equal(box.disabled,false,c);
    assert.equal(box.querySelector('svg'),null,`${c}: sem a seta, como a Cor`);assert.equal(box.hasAttribute('data-p2-obrigatorio'),false,c);
  }
  assert.equal(b.caixa('composicao').textContent,'—');assert.ok(b.caixa('composicao').classList.contains('is-vazio'));
  assert.equal(b.caixa('produto_modelo').textContent,'M1 Listrada');assert.ok(!b.caixa('produto_modelo').classList.contains('is-vazio'));
  assert.equal(b.caixa('composicao').title,'Só as composições do centro de custo Mala (Cadastros › Produtos composição).');
  assert.equal(b.caixa('produto_modelo').title,'Só os modelos do centro de custo Mala (Cadastros › Produtos modelo).');
  const modelo=b.cell('modelo').querySelector('input');
  assert.deepEqual([b.cell('modelo').querySelector('label').firstChild.textContent,modelo.getAttribute('aria-label'),modelo.value,modelo.disabled,modelo.hasAttribute('data-p2-obrigatorio'),modelo.title],
    ['Modelo do certificado','Modelo do certificado','',true,false,'Sem certificado: vazio.']);
  // O modelo da linha da Tabela de Preços (ABS) não aparece mais em lugar nenhum do CERTIFICADO.
  assert.doesNotMatch([...d.querySelectorAll('.product-group[data-grupo=certificado] input')].map(i=>i.value).join('|'),/ABS/);
  withRealCss(d);assert.equal(b.w.getComputedStyle(modelo).backgroundColor,'rgb(246, 247, 249)','travado: fundo cinza');
  // dg002.pi+a001.pi (Celular, Anatel): Composição "Kit 1" (reconhecida pelo código); Produto modelo "—";
  // Modelo do certificado * "USM001".
  const k=await menusEditor(dg002kit(),{rules:regrasDg002(),composicoes:kitsM208,modelos:modelosM208});
  assert.deepEqual([k.caixa('composicao').textContent,k.caixa('produto_modelo').textContent],['Kit 1','—']);
  assert.equal(k.caixa('composicao').title,'Kit 1: +a001.pi. Só as composições do centro de custo Celular (Cadastros › Produtos composição).');
  assert.equal(k.caixa('produto_modelo').title,'Só os modelos do centro de custo Celular (Cadastros › Produtos modelo).');
  const km=k.cell('modelo').querySelector('input');
  assert.deepEqual([k.cell('modelo').querySelector('label').firstChild.textContent,km.value,km.disabled,km.getAttribute('data-p2-obrigatorio')],['Modelo do certificado *','USM001',true,'ok']);
  // Nada disso lê os cadastros antes de abrir o menu nem vai no "Salvar produto".
  assert.equal(k.mine('/api/produto-cadastros/composicoes').length+k.mine('/api/produto-cadastros/modelos').length,0);
  fecharCadastro(k.document,{mexe:true});await ticks();
  assert.deepEqual(k.requests.map(r=>r.kind),['product.update']);
  for(const key of ['composicao','composicao_id','produto_modelo','produto_modelo_id','modelo'])assert.equal(key in k.requests[0].payload.data,false,key);
});

test('M-211: the Composição menu lists only the centro\'s compositions A–Z with the number in order and the structure with the product tag; the recognized one comes checked, choosing another saves, unchecking goes back to the recognized one',async()=>{
  const e=await menusEditor(dg002kit(),{rules:regrasDg002(),composicoes:[...kitsM208,{id:'K10',nome:'Kit 10',centro_custo_id:'CEL',centro_custo:'Celular',estrutura:'+A005'},{id:'KM',nome:'Kit Mala',centro_custo_id:'MAL',centro_custo:'Mala',estrutura:'+a001'}],modelos:modelosM208});
  const m=porCentroM211(e);
  const menu=await e.abrir('composicao');
  assert.equal(menu.getAttribute('aria-label'),'Composição');
  assert.deepEqual(m.lidas('composicao').map(c=>[c.url,c.method,c.credentials]),[['/api/produto-cadastros/composicoes?centro_custo_id=CEL','GET','same-origin']]);
  assert.deepEqual(m.notas('composicao'),['Só as composições do centro de custo Celular.']);
  // Kit 2 antes de Kit 10; a estrutura de cada opção com a tag do produto (.pi) em cada peça; a do Kit Mala
  // (outro centro) não entra; a reconhecida pelo código (Kit 1) vem marcada.
  assert.deepEqual(m.linhas('composicao'),[['Kit 1','+a001.pi',true],['Kit 2','+a003.pi',false],['Kit 3','+a004.pi',false],['Kit 4','+a003.pi+a004.pi',false],['Kit 5','+a004.pi+a019.pi',false],['Kit 6','+a003.pi+a019.pi',false],['Kit 7','+a020.pi',false],['Kit 8','+a003.pi+a019.pi+a020.pi',false],['Kit 10','+a005.pi',false]]);
  // A estrutura em letra de máquina 12px cinza, à direita; o menu no padrão (opções 12px, 280px).
  withRealCss(e.document);
  const est=e.w.getComputedStyle(menu.querySelector('.p2-menu-estrutura'));
  assert.match(est.fontFamily,/monospace/);assert.deepEqual([est.fontSize,est.color,est.marginLeft],['12px','rgb(107, 114, 128)','auto']);
  assert.deepEqual([e.w.getComputedStyle(menu).width,e.w.getComputedStyle(menu.querySelector('.p2-menu-linha')).fontSize],['280px','12px']);
  // Marcar a reconhecida de novo não grava nada (ela vem do código).
  await m.clicar('composicao','Kit 1');
  assert.equal(e.calls.filter(c=>c.method==='PUT').length,0);assert.equal(e.document.querySelector('[data-p2-menu-box]'),null);
  // Escolher outra grava na hora, pelo código sem a tag, e fecha o menu.
  await e.abrir('composicao');await m.clicar('composicao','Kit 4');
  const put=e.calls.filter(c=>c.method==='PUT').at(-1);
  assert.deepEqual([put.path,put.body,put.credentials],['/api/produto-regras/dg002.pi%2Ba001.pi',{composicao_id:'K4'},'same-origin']);
  assert.equal(e.caixa('composicao').textContent,'Kit 4');assert.equal(e.document.querySelector('[data-p2-menu-box]'),null);
  assert.equal(e.notice(),'Composição de dg002+a001: Kit 4.');
  assert.equal(e.caixa('composicao').title,'Kit 4: +a003.pi+a004.pi. Só as composições do centro de custo Celular (Cadastros › Produtos composição).');
  await e.abrir('composicao');assert.deepEqual(m.linhas('composicao').filter(l=>l[2]),[['Kit 4','+a003.pi+a004.pi',true]]);
  // Desmarcar a escolhida tira a escolha (null) e volta à reconhecida pelo código.
  await m.clicar('composicao','Kit 4');
  assert.deepEqual(e.calls.filter(c=>c.method==='PUT').at(-1).body,{composicao_id:null});
  assert.equal(e.caixa('composicao').textContent,'Kit 1');assert.equal(e.notice(),'Composição de dg002+a001: Kit 1 (reconhecida pelo código).');
  // Nada passou pelo ERP nem deixou o cadastro "sujo"; lido de novo a cada abertura.
  assert.deepEqual(e.requests,[]);assert.equal(mudouM362(e),false);
  assert.equal(m.lidas('composicao').length,3);
  // Kit 8, e não Kit 7, para dg002.pi+a003.pi+a019.pi+a020.pi (a estrutura inteira, nunca "termina com").
  const k8=await menusEditor(dg002kit({sku:'dg002.pi+a003.pi+a019.pi+a020.pi'}),{rules:regrasDg002({sku:'dg002.pi+a003.pi+a019.pi+a020.pi',sku_base:'dg002+a003+a019+a020'}),composicoes:kitsM208});
  assert.equal(k8.caixa('composicao').textContent,'Kit 8');
  assert.equal(k8.caixa('composicao').title,'Kit 8: +a003.pi+a019.pi+a020.pi. Só as composições do centro de custo Celular (Cadastros › Produtos composição).');
  // Código sem "+": nenhuma reconhecida.
  const simples=await menusEditor(dg115(),{rules:regrasDg115(),composicoes:kitsM208});
  assert.equal(simples.caixa('composicao').textContent,'—');
});

test('M-211: Produto modelo — only the centro\'s models A–Z with the number in order (M1 … M6, ME1, ME2, P1 … P8); one per product, saved at once (also in modo Consulta), unchecking leaves none; a refusal puts the box back',async()=>{
  const e=await menusEditor(b019(),{rules:regrasB019(),composicoes:kitsM208,modelos:modelosM208,consulta:{active:true}});
  const m=porCentroM211(e);
  assert.ok(e.document.querySelector('#product-edit-form.read-only'));assert.equal(e.caixa('produto_modelo').disabled,false);
  await e.abrir('produto_modelo');
  assert.deepEqual(m.lidas('produto_modelo').map(c=>c.url),['/api/produto-cadastros/modelos?centro_custo_id=MAL']);
  assert.deepEqual(m.notas('produto_modelo'),['Só os modelos do centro de custo Mala.']);
  assert.deepEqual(m.linhas('produto_modelo').map(([n,,on])=>[n,on]),MODELOS_M208.map(n=>[n,n==='M1 Listrada']));
  assert.ok(m.linhas('produto_modelo').every(([,est])=>est===null),'sem estrutura no Modelo');
  // Marcar outra troca.
  await m.clicar('produto_modelo','P2 Arco');
  assert.deepEqual(e.calls.filter(c=>c.method==='PUT').at(-1).body,{produto_modelo_id:'MD-P2'});
  assert.equal(e.caixa('produto_modelo').textContent,'P2 Arco');assert.equal(e.notice(),'Produto modelo de b019.12.24: P2 Arco.');
  // Desmarcar a marcada: sem produto modelo.
  await e.abrir('produto_modelo');await m.clicar('produto_modelo','P2 Arco');
  assert.deepEqual(e.calls.filter(c=>c.method==='PUT').at(-1).body,{produto_modelo_id:null});
  assert.equal(e.caixa('produto_modelo').textContent,'—');assert.ok(e.caixa('produto_modelo').classList.contains('is-vazio'));
  assert.equal(e.notice(),'b019.12.24 ficou sem produto modelo.');
  // O DaVinci recusa: a caixa volta ao que era e a tela mostra o motivo dele.
  await e.abrir('produto_modelo');await m.clicar('produto_modelo','M1 Listrada');assert.equal(e.caixa('produto_modelo').textContent,'M1 Listrada');
  e.box.porCentroRecusa={status:400,body:{detail:{code:'produto_modelo_invalido',message:'Modelo não encontrado: ele pode ter sido excluído em Cadastros › Produtos modelo. Feche e abra o produto de novo.'}}};
  await e.abrir('produto_modelo');await m.clicar('produto_modelo','M2 Lisa');
  assert.equal(e.caixa('produto_modelo').textContent,'M1 Listrada');assert.equal(e.document.querySelector('[data-p2-menu-box]'),null);
  assert.equal(e.notice(),'Modelo não encontrado: ele pode ter sido excluído em Cadastros › Produtos modelo. Feche e abra o produto de novo.');
  assert.ok(e.document.getElementById('notice').classList.contains('error'));
  assert.deepEqual(e.requests,[]);
});

test('M-211: centro without cadastros shows only the sentence; a product without centro locks both boxes ("Escolha o centro de custo antes."); after changing the centro the menu warns about the current value of another centro without changing it',async()=>{
  // Centro sem cadastro (Mala não tem composição): só a frase, sem a nota do alto.
  const e=await menusEditor(b019(),{rules:regrasB019(),composicoes:kitsM208,modelos:modelosM208});
  const m=porCentroM211(e);
  const menu=await e.abrir('composicao');
  assert.deepEqual(m.notas('composicao'),['Nenhuma composição cadastrada no centro de custo Mala.']);
  assert.equal(menu.querySelectorAll('input[type=checkbox]').length,0);
  // Trocar o centro para Celular: o Produto modelo atual (M1 Listrada, do centro Mala) fica, e o menu avisa.
  e.caixa('composicao').click();await ticks();
  await e.abrir('centro_custo');await e.marcar('centro_custo','Celular');
  assert.deepEqual(e.calls.filter(c=>c.method==='PUT').at(-1).body,{centro_custo_id:'CEL'});
  assert.equal(e.caixa('produto_modelo').textContent,'M1 Listrada');
  assert.equal(e.caixa('produto_modelo').title,'Só os modelos do centro de custo Celular (Cadastros › Produtos modelo).');
  await e.abrir('produto_modelo');
  assert.deepEqual(m.notas('produto_modelo'),['O modelo atual M1 Listrada é do centro Mala.','Nenhum modelo cadastrado no centro de custo Celular.']);
  assert.equal(m.lidas('produto_modelo').at(-1).url,'/api/produto-cadastros/modelos?centro_custo_id=CEL');
  // A Composição segue o centro novo na hora: os kits de Celular (b019.12.24 não tem "+": nenhum marcado).
  await e.abrir('composicao');
  assert.deepEqual(m.notas('composicao'),['Só as composições do centro de custo Celular.']);
  assert.equal(m.linhas('composicao').length,8);assert.ok(m.linhas('composicao').every(([,,on])=>!on));
  // A composição escolhida de um centro e o centro trocado depois: o aviso no alto, sem trocar sozinha.
  await m.clicar('composicao','Kit 2');assert.equal(e.caixa('composicao').textContent,'Kit 2');
  await e.abrir('centro_custo');await e.marcar('centro_custo','Eletro');
  assert.equal(e.caixa('composicao').textContent,'Kit 2');
  await e.abrir('composicao');
  assert.deepEqual(m.notas('composicao'),['A composição atual Kit 2 é do centro Celular.','Nenhuma composição cadastrada no centro de custo Eletro.']);
  // Produto sem centro (nem escolhido nem herdado): as duas caixas travadas, com a dica; não abrem.
  const sem=await menusEditor(b019(),{rules:regrasB019({centro_custo_herdado:null,centro_custo_origem:null,_produto_modelo:null}),composicoes:kitsM208,modelos:modelosM208});
  for(const c of ['composicao','produto_modelo']){
    assert.equal(sem.caixa(c).disabled,true,c);assert.equal(sem.caixa(c).title,'Escolha o centro de custo antes.');assert.equal(sem.caixa(c).textContent,'—');
    sem.caixa(c).click();await ticks();
  }
  assert.equal(sem.document.querySelector('[data-p2-menu-box]'),null);
  assert.equal(sem.mine('/api/produto-cadastros/composicoes').length+sem.mine('/api/produto-cadastros/modelos').length,0);
});

test('M-211: who is not admin sees Composição and Produto modelo locked; without the DaVinci they are "—" and locked; the reserve of the Modelo do certificado never shows the line model',async()=>{
  const v=await menusEditor(dg002kit(),{rules:regrasDg002({pode_editar:false}),composicoes:kitsM208,modelos:modelosM208});
  for(const c of ['composicao','produto_modelo']){assert.equal(v.caixa(c).disabled,true,c);assert.match(v.caixa(c).title,/\nSó o administrador altera\.$/);}
  assert.equal(v.caixa('composicao').textContent,'Kit 1');
  v.caixa('composicao').click();await ticks();assert.equal(v.mine('/api/produto-cadastros/composicoes').length,0);
  // DaVinci sem resposta: "—", travadas, com a dica de sempre.
  const off=await menusEditor(b019(),{status:502,composicoes:kitsM208,modelos:modelosM208});
  for(const c of ['composicao','produto_modelo']){assert.equal(off.caixa(c).disabled,true);assert.equal(off.caixa(c).textContent,'—');assert.match(off.caixa(c).title,/Não consegui ler do DaVinci/);}
  // A reserva do Modelo do certificado: sem certificado na cópia da Tabela de Preços do ERP, vazio (nunca o
  // ABS da linha), sem " *" e sem marca; com certificado, como antes (o da cópia, travado).
  const om=off.cell('modelo').querySelector('input');
  assert.deepEqual([off.cell('modelo').querySelector('label').firstChild.textContent,om.value,om.disabled,om.hasAttribute('data-p2-obrigatorio')],['Modelo do certificado','',true,false]);
  assert.equal(om.title,'Sem certificado: vazio.\nNão consegui ler do DaVinci agora. Feche e abra o produto de novo.');
  const comCert=await menusEditor(dg115M125(),{status:502});
  const cm=comCert.cell('modelo').querySelector('input');
  assert.deepEqual([comCert.cell('modelo').querySelector('label').firstChild.textContent,cm.value,cm.disabled],['Modelo do certificado *','USM003',true]);
});

// M-186 (30/11/2026): EAN liberado para preencher (só o administrador; molde do Modelo da M-142) e M-187
// (30/11/2026): Garantia (meses) depois de Validade, só leitura. O DaVinci de mentira faz o que o servidor
// faz (routers/produto_regras + services/produto_ean): confere o EAN com as mesmas mensagens, grava só os
// algarismos pelo código sem a tag, o que vale = o digitado > o da linha (linhaEan), e devolve o aviso de
// EAN repetido (`repetidos`: EAN → aviso). A garantia é a da linha (linha.garantia_meses) e a origem.
const EAN_B026='7908855904746',EAN_DG054='7908855913168';
const EAN_FORMATO='EAN inválido: use só números, com 8, 12, 13 ou 14 dígitos. Nada foi gravado.';
const EAN_DIGITO='EAN inválido: o último número (dígito verificador) não confere. Nada foi gravado.';
const AVISO_B026='Atenção: o mesmo EAN está em b026.24 (Mala Chanfrada M3 tamanho 24 - Prata).';
function eanComoServidor(v){
  if(v===null||(typeof v==='string'&&!v.trim()))return {ean:null};
  if(typeof v!=='string')return {erro:EAN_FORMATO};
  const t=v.replace(/[\s-]+/g,'');
  if(!/^[0-9]+$/.test(t)||![8,12,13,14].includes(t.length))return {erro:EAN_FORMATO};
  const corpo=[...t.slice(0,-1)].reverse(),soma=corpo.reduce((a,c,i)=>a+Number(c)*(i%2===0?3:1),0);
  return /^0+$/.test(t)||(10-soma%10)%10!==Number(t.at(-1))?{erro:EAN_DIGITO}:{ean:t};
}
async function eanEditor(product,{rules,linhaEan=null,repetidos={},consulta,status=200}={}){
  const ctx=await setup({products:[product],categories:categoriasM73,...(consulta?{consulta}:{})});
  const w=ctx.dom.window,calls=[];w.HTMLElement.prototype.scrollIntoView=()=>{};
  const data=JSON.parse(JSON.stringify(rules)),plain=w.fetch,srv={recusa:null};
  const reply=(st,body)=>({ok:st<400,status:st,json:async()=>JSON.parse(JSON.stringify(body??null))});
  const resposta=(aviso=null)=>{const ean=data.ean??null;return comoServidorM142({...data,ean,ean_efetivo:ean||linhaEan||null,ean_origem:ean?'digitado':linhaEan?'linha':null,ean_aviso:aviso,avisos:aviso?[aviso]:[]});};
  w.fetch=async(url,options={})=>{
    url=String(url);const path=url.split('?')[0],method=options.method||'GET',body=options.body?JSON.parse(options.body):undefined;
    if(path==='/api/produto-regras/lista')return reply(404,{});
    if(!['/api/produto-regras/','/api/produto-midias/','/api/pricing/mega/products/'].some(p=>path.startsWith(p)))return plain(url,options);
    calls.push({url,path,method,body,credentials:options.credentials});
    if(!path.startsWith('/api/produto-regras/'))return reply(404,{});
    if(status>=400)return reply(status,{});
    if(method==='PUT'){
      if(srv.recusa){const r=srv.recusa;srv.recusa=null;return reply(r.status,r.body);}
      if('ean' in body){const r=eanComoServidor(body.ean);if(r.erro)return reply(400,{detail:{code:'ean_invalido',message:r.erro}});data.ean=r.ean;return reply(200,resposta(r.ean?repetidos[r.ean]||null:null));}
    }
    return reply(200,resposta());
  };
  ctx.document.querySelector('nav [data-page=products]').click();ctx.document.querySelector(`[data-edit-product="${product.sku}"]`).click();
  await ticks();
  const d=ctx.document,cell=campo=>d.querySelector(`[data-campo=${campo}]`);
  const change=async(el,value)=>{el.value=value;el.dispatchEvent(new w.Event('change',{bubbles:true}));await ticks();};
  const key=(el,k)=>{const ev=new w.KeyboardEvent('keydown',{key:k,bubbles:true,cancelable:true});el.dispatchEvent(ev);return ev;};
  return {...ctx,w,calls,data,srv,cell,change,key,ean:()=>cell('ean').querySelector('input'),garantia:()=>cell('garantia').querySelector('input'),notice:()=>d.getElementById('notice').textContent,erro:()=>d.getElementById('notice').classList.contains('error'),puts:()=>calls.filter(c=>c.method==='PUT')};
}
// As linhas do pedido (30/11/2026): A17 Pro Max (dg052,dg053,dg054; EAN do dg054 7908855913168) e C17
// (dg106,dg107,dg108; garantia 12).
const linhaA17={...linhaUranyx,id:'LA17',nome:'uranyx A17 pro max 12.128',codigos:['dg052','dg053','dg054'],garantia_meses:12};
const linhaC17={...linhaUranyx,id:'LC17',nome:'uranyx C17 16.128',codigos:['dg106','dg107','dg108'],garantia_meses:12};
const dg054=(extra={})=>fullProduct({sku:'dg054.sp',name:'Uranyx A17 Pro Max 12.128 - Branco',category:{version:1,id:'c3',path:[{name:'Celular'}]},price_table:{line:'dg052,dg053,dg054',line_name:'uranyx A17 pro max 12.128',department:'Celular',pricing_id:'LA17',ean:EAN_DG054,certificate:'',certificate_number:'',certificate_valid_until:'',model:'A17 Pro Max',warranty_months:12,priority:'sp',photos_url:'',packaging_url:''},...extra});
const regrasDg054=(extra={})=>({...regrasVazias,sku:'dg054.sp',sku_base:'dg054',centro_custo_id:null,centro_custo:null,centro_custo_herdado:{id:'CEL',nome:'Celular'},centro_custo_origem:'do departamento da linha da Tabela de Preços',linha:JSON.parse(JSON.stringify(linhaA17)),...extra});
const dg107=(extra={})=>fullProduct({sku:'dg107.sp',name:'Uranyx C17 16.128 - Laranja',category:{version:1,id:'c3',path:[{name:'Celular'}]},price_table:{line:'dg106,dg107,dg108',line_name:'uranyx C17 16.128',department:'Celular',pricing_id:'LC17',ean:'7908855929169',certificate:'',certificate_number:'',certificate_valid_until:'',model:'',warranty_months:12,priority:'sp',photos_url:'',packaging_url:''},...extra});
const regrasDg107=(extra={})=>({...regrasVazias,sku:'dg107.sp',sku_base:'dg107',centro_custo_id:null,centro_custo:null,centro_custo_herdado:{id:'CEL',nome:'Celular'},centro_custo_origem:'do departamento da linha da Tabela de Preços',linha:JSON.parse(JSON.stringify(linhaC17)),...extra});

test('M-186: z2813.mala (no line) — the admin types the EAN, also in modo Consulta; the screen checks it like the DaVinci (spaces and hyphens out, 8/12/13/14 digits, GS1 check digit, all zeros refused) and saves only the digits on leaving the box; the repeated EAN warning comes along; Esc, Enter, blank erases; Salvar produto never sends it',async()=>{
  const e=await eanEditor(z2813(),{rules:regrasZ2813({sku_base:'z2813.mala'}),consulta:{active:true},repetidos:{[EAN_B026]:AVISO_B026}});
  const d=e.document,label=e.cell('ean').querySelector('label'),gtin=' O GTIN do cadastro, que vai na nota, é 7908855913168.';
  assert.ok(d.querySelector('#product-edit-form.read-only'));
  assert.equal(label.firstChild.textContent,'EAN');assert.ok(label.classList.contains('p2-regra'));
  const i=e.ean();
  assert.deepEqual([i.value,i.disabled,i.readOnly,i.name,i.maxLength,i.inputMode,i.hasAttribute('data-p2-ean'),i.hasAttribute('data-p2-obrigatorio')],['',false,false,'',20,'numeric',true,false]);
  assert.equal(i.title,'Nada digitado. Digitado, vale para o código z2813.mala em todas as tags.'+gtin);assert.equal(label.title,i.title);
  // Branco e digitável no modo Consulta (vence a trava geral do formulário), como o Modelo.
  withRealCss(d);const css=e.w.getComputedStyle(i);
  assert.deepEqual([css.pointerEvents,css.backgroundColor],['auto','rgb(255, 255, 255)']);
  // A tela confere antes: recusado, nada vai ao DaVinci, o motivo em vermelho e a caixa volta ao que era.
  for(const [ruim,msg] of [['7908855904745',EAN_DIGITO],['0000000000000',EAN_DIGITO],['123',EAN_FORMATO],['79088559O4746',EAN_FORMATO],['790885590474612',EAN_FORMATO],['-',EAN_FORMATO]]){
    await e.change(e.ean(),ruim);
    assert.equal(e.puts().length,0,ruim);assert.equal(e.notice(),msg,ruim);assert.ok(e.erro(),ruim);assert.equal(e.ean().value,'',ruim);
  }
  // 8, 12, 13 e 14 dígitos com o verificador certo passam (a mesma conta do DaVinci).
  for(const bom of ['96385074','036000291452',EAN_B026,'10012345678902'])assert.deepEqual({...e.w.p2EanLimpo(bom)},{ean:bom},bom);
  assert.deepEqual({...e.w.p2EanLimpo('10012345678901')},{erro:EAN_DIGITO});assert.deepEqual({...e.w.p2EanLimpo('  ')},{ean:null});
  // O exemplo do pedido: digitando 7908855904746 (com espaços e hífens), grava só os algarismos e avisa b026.24.
  await e.change(e.ean(),' 7908-8559-04746 ');
  assert.deepEqual(e.puts().map(c=>[c.url,c.body,c.credentials]),[['/api/produto-regras/z2813.mala?categoria=Celular',{ean:EAN_B026},'same-origin']]);
  assert.equal(e.ean().value,EAN_B026);assert.equal(e.notice(),`EAN de z2813.mala: ${EAN_B026}. ${AVISO_B026}`);assert.equal(e.erro(),false);
  assert.equal(e.ean().title,'Digitado para este produto. Vale para o código z2813.mala em todas as tags. Em branco apaga o digitado (volta o da linha da Tabela de Preços, se ela tiver).'+gtin);
  // Sem repetido: só o EAN.
  const outro='7908855900007';
  await e.change(e.ean(),outro);assert.equal(e.notice(),`EAN de z2813.mala: ${outro}.`);
  // Sem mudança (o mesmo, ou os mesmos algarismos com hífen), nada acontece.
  await e.change(e.ean(),outro);await e.change(e.ean(),'7908855-900007');
  assert.equal(e.puts().length,2);assert.equal(e.ean().value,outro);
  // Esc volta ao que era sem chamar o DaVinci; Enter sai da caixa sem enviar o formulário do produto.
  e.ean().value='7908';e.key(e.ean(),'Escape');
  assert.equal(e.ean().value,outro);assert.equal(e.puts().length,2);
  assert.equal(e.key(e.ean(),'Enter').defaultPrevented,true);
  // O DaVinci recusando: vermelho, com o motivo dele, e a caixa volta ao que era.
  e.srv.recusa={status:403,body:{detail:'Só administradores podem fazer isso.'}};
  await e.change(e.ean(),EAN_B026);
  assert.equal(e.notice(),'Só administradores podem fazer isso.');assert.ok(e.erro());assert.equal(e.ean().value,outro);
  // Em branco apaga o digitado (sem linha: fica vazio).
  await e.change(e.ean(),'');
  assert.deepEqual(e.puts().at(-1).body,{ean:null});assert.equal(e.ean().value,'');
  assert.equal(e.notice(),'EAN digitado de z2813.mala apagado.');
  // Em branco de novo, sem nada digitado: nada grava.
  const antes=e.puts().length;await e.change(e.ean(),' ');assert.equal(e.puts().length,antes);assert.equal(e.ean().value,'');
  assert.deepEqual(e.requests,[],'nada vai ao ERP');assert.equal(mudouM362(e),false,'o EAN grava à parte: o cadastro não fica "sujo"');
  // Fora do modo Consulta: o "Salvar produto" não leva o EAN; o GTIN (o da nota) continua o de sempre.
  const f=await eanEditor(z2813(),{rules:regrasZ2813({sku_base:'z2813.mala'})});
  await f.change(f.ean(),EAN_B026);
  fecharCadastro(f.document,{mexe:true});await ticks();
  assert.deepEqual(f.requests.map(r=>r.kind),['product.update']);
  const salvo=f.requests[0].payload.data;
  for(const k of ['ean','ean_efetivo','price_table'])assert.equal(k in salvo,false,k);
  assert.equal(salvo.gtin,'7908855913168');
});

test('M-186: dg054.sp shows 7908855913168 from the line; blank with nothing typed tells it; typed over it, blank goes back to the line; who is not admin sees it locked; without the DaVinci the ERP copy, locked',async()=>{
  const e=await eanEditor(dg054(),{rules:regrasDg054(),linhaEan:EAN_DG054});
  assert.deepEqual(e.calls.filter(c=>c.method==='GET'&&c.path.startsWith('/api/produto-regras/')).map(c=>c.url),['/api/produto-regras/dg054.sp?linha=LA17&categoria=Celular']);
  assert.deepEqual([e.ean().value,e.ean().disabled],[EAN_DG054,false]);
  // O GTIN do cadastro é o mesmo: a dica não fala dele.
  assert.equal(e.ean().title,'O da linha da Tabela de Preços (nada digitado). Digitado, vale para o código dg054 em todas as tags.');
  await e.change(e.ean(),'');
  assert.equal(e.puts().length,0);assert.equal(e.ean().value,EAN_DG054);
  assert.equal(e.notice(),`EAN de dg054: nada digitado; vale o da linha da Tabela de Preços (${EAN_DG054}).`);assert.equal(e.erro(),false);
  const novo='7908855900007';
  await e.change(e.ean(),novo);
  assert.deepEqual(e.puts().at(-1).body,{ean:novo});assert.equal(e.ean().value,novo);assert.equal(e.notice(),`EAN de dg054: ${novo}.`);
  assert.match(e.ean().title,/^Digitado para este produto\. Vale para o código dg054 em todas as tags\./);
  assert.match(e.ean().title,/ O GTIN do cadastro, que vai na nota, é 7908855913168\.$/,'GTIN diferente do EAN: na dica');
  await e.change(e.ean(),'');
  assert.deepEqual(e.puts().at(-1).body,{ean:null});assert.equal(e.ean().value,EAN_DG054);
  assert.equal(e.notice(),`EAN digitado de dg054 apagado: vale o da linha da Tabela de Preços (${EAN_DG054}).`);
  // Quem não é administrador: travado, com a dica; sair da caixa não grava.
  const v=await eanEditor(dg054(),{rules:regrasDg054({pode_editar:false}),linhaEan:EAN_DG054,consulta:{active:true}});
  assert.equal(v.ean().disabled,true);assert.equal(v.ean().title,'O da linha da Tabela de Preços (nada digitado). Digitado, vale para o código dg054 em todas as tags.\nSó o administrador altera.');
  assert.equal(v.cell('ean').querySelector('label').title,v.ean().title,'no rótulo também: a caixa travada não recebe o mouse no modo Consulta');
  await v.change(v.ean(),novo);assert.equal(v.puts().length,0);
  // Sem resposta do DaVinci: o da cópia da Tabela de Preços do ERP, travado.
  const off=await eanEditor(dg054(),{rules:regrasDg054(),status:502});
  assert.deepEqual([off.ean().value,off.ean().disabled],[EAN_DG054,true]);
  assert.equal(off.ean().title,'Lido da Tabela de Preços do DaVinci.\nNão consegui ler do DaVinci agora. Feche e abra o produto de novo.');
  await off.change(off.ean(),novo);assert.equal(off.puts().length,0);
});

test('M-187: Garantia (meses) right after Validade, read only — the line one (12, 0, empty), the certificate one (the line\'s, not the menu\'s), none without a line; the hint says where it comes from; without the DaVinci the ERP copy',async()=>{
  const e=await eanEditor(dg107(),{rules:regrasDg107()});
  const box=e.cell('garantia');
  assert.deepEqual([...e.document.querySelectorAll('.product-group[data-grupo=certificado] .product-group-cells>[data-campo]')].map(c=>c.dataset.campo),['ean','certificado','modelo','numero','validade','garantia']);
  assert.equal(box.querySelector('label').firstChild.textContent,'Garantia (meses)');
  const g=e.garantia();
  assert.deepEqual([g.value,g.disabled,g.name,g.hasAttribute('data-p2-obrigatorio')],['12',true,'',false]);
  const daLinha='Da linha da Tabela de Preços (uranyx C17 16.128): vale para todas as cores da linha. Só leitura; muda em Tabela de Preços › Produtos.';
  assert.equal(g.title,daLinha);assert.equal(box.querySelector('label').title,daLinha);
  // Fundo cinza, como Número e Validade.
  withRealCss(e.document);assert.equal(e.w.getComputedStyle(g).backgroundColor,e.w.getComputedStyle(e.cell('numero').querySelector('input')).backgroundColor);
  const com=async(linha,extra={})=>(await eanEditor(dg107(),{rules:regrasDg107({linha:{...JSON.parse(JSON.stringify(linhaC17)),...linha},...extra})})).garantia();
  const zero=await com({garantia_meses:0});
  assert.deepEqual([zero.value,zero.title],['0','Da linha da Tabela de Preços (uranyx C17 16.128): vale para todas as cores da linha; 0 = sem garantia. Só leitura; muda em Tabela de Preços › Produtos.']);
  const vazia=await com({garantia_meses:null});
  assert.deepEqual([vazia.value,vazia.title],['',daLinha]);
  // O certificado com garantia passa a dele às linhas: a dica fala do certificado (o rótulo do menu).
  const mb20=certOutM142(certsM142.find(c=>c.id==='F-MB20'));
  const doMb20='Do certificado mala de bordo — MB-20 — Inmetro 012345/2026: vale para todos os produtos dele. Só leitura; muda em Tabela de Preços › Produtos.';
  const cert=await com({garantia_meses:12},{garantia_origem:'certificado',garantia_certificado:mb20.rotulo,certificado:certDoProduto('dg107','coluna_sku',mb20)});
  assert.deepEqual([cert.value,cert.title],['12',doMb20]);
  // O certificado que dá a garantia é o DA LINHA (garantia_certificado), não o do menu (o da família
  // do código): com o menu noutro certificado (ou em nenhum), a dica fala do da linha.
  const outro=await com({garantia_meses:12},{garantia_origem:'certificado',garantia_certificado:mb20.rotulo,certificado:certDoProduto('dg107','coluna_sku',certUSM003)});
  assert.deepEqual([outro.value,outro.title],['12',doMb20]);
  const semMenu=await com({garantia_meses:12},{garantia_origem:'certificado',garantia_certificado:mb20.rotulo,certificado:certDoProduto('dg107','nenhum')});
  assert.equal(semMenu.title,doMb20);
  // O do menu com garantia, mas a linha em outro (ou em nenhum: códigos da linha em certificados
  // diferentes): a garantia é a da linha.
  const daLinhaMesmo=await com({garantia_meses:12},{garantia_origem:'linha',certificado:certDoProduto('dg107','coluna_sku',mb20)});
  assert.deepEqual([daLinhaMesmo.value,daLinhaMesmo.title],['12',daLinha]);
  // Sem linha (o exemplo z2813.mala): vazia.
  const z=await eanEditor(z2813(),{rules:regrasZ2813({sku_base:'z2813.mala'})});
  assert.deepEqual([z.garantia().value,z.garantia().title],['','Sem linha na Tabela de Preços: garantia não cadastrada. Só leitura.']);
  // Sem resposta do DaVinci: a da cópia do ERP (price_table.warranty_months), como Número e Validade.
  const off=await eanEditor(dg107({price_table:{...dg107().price_table,warranty_months:3}}),{rules:regrasDg107(),status:502});
  assert.deepEqual([off.garantia().value,off.garantia().title],['3','Lido da Tabela de Preços do DaVinci']);
  const semLinha=await eanEditor(z2813(),{rules:regrasZ2813(),status:502});
  assert.equal(semLinha.garantia().value,'');
});

test('M-187: choosing a Certificado with a warranty refreshes Garantia (meses) with the answer, like Número and Validade',async()=>{
  const linha={...JSON.parse(JSON.stringify(linhaC17)),garantia_meses:3};
  const e=await certEditor(dg107(),{rules:regrasDg107({linha})});
  // O servidor: a certificação com garantia passa a dela às linhas do código (services/certificacao_produto).
  const plain=e.w.fetch;
  e.w.fetch=async(url,options={})=>{
    const r=await plain(url,options);if(options.method!=='PUT')return r;
    const body=await r.json();const c=body.certificado;
    if(c?.garantia_meses!==null&&c?.garantia_meses!==undefined&&body.linha){body.linha.garantia_meses=c.garantia_meses;body.garantia_origem='certificado';body.garantia_certificado=c.rotulo;linha.garantia_meses=c.garantia_meses;}
    return {ok:r.ok,status:r.status,json:async()=>body};
  };
  assert.equal(e.caixa('garantia').value,'3');
  await e.abrir('certificado');await e.marcar('certificado','mala de bordo — MB-20 — Inmetro 012345/2026');
  assert.deepEqual(e.valores(),['MB-20','Inmetro','012345/2026','31/03/2027']);
  assert.equal(e.caixa('garantia').value,'12');
  assert.equal(e.caixa('garantia').title,'Do certificado mala de bordo — MB-20 — Inmetro 012345/2026: vale para todos os produtos dele. Só leitura; muda em Tabela de Preços › Produtos.');
});

// M-143 (28/11/2026): Categoria de venda conforme o Centro de custo. O DaVinci de mentira (menusEditor)
// faz o que o servidor faz (services/produto_categoria_venda): sem linha, as ativas da tabela de contas
// do centro que vale, a guardada no produto e o aviso quando o centro muda; com linha, a da linha.
test('M-143: z2813.mala without a line — Categoria de venda is free (also in modo Consulta) with the active categories of the cost center table A–Z, saves on the product at once without confirmation, unchecking empties it, and the price is never touched',async()=>{
  const e=await menusEditor(z2813(),{rules:regrasZ2813(),consulta:{active:true}});
  const box=e.caixa('categoria_venda');
  assert.equal(e.cell('categoria_venda').querySelector('label').firstChild.textContent,'Categoria de venda *');
  assert.deepEqual([box.textContent,box.disabled,!!box.querySelector('svg.p2-menu-seta'),box.getAttribute('data-p2-obrigatorio')],['—',false,true,'vazio']);
  assert.equal(box.title,'Categorias de Contas Celular (pelo centro de custo Celular).\nObrigatório. Sem linha na Tabela de Preços, fica guardada no produto.');
  let menu=await e.abrir('categoria_venda');
  assert.equal(menu.querySelector('.p2-menu-nota').textContent,'Categorias de Contas Celular (pelo centro de custo Celular).');
  assert.deepEqual(e.opcoes('categoria_venda'),[['Acessórios',false],['Regular',false],['Robusto',false]]);
  await e.marcar('categoria_venda','Regular');
  assert.equal(e.document.getElementById('p2-confirmar'),null,'sem confirmação');
  assert.deepEqual(e.mine('/api/produto-regras/').filter(c=>c.method==='PUT').map(c=>[c.url,c.body,c.credentials]),[['/api/produto-regras/z2813.mala?categoria=Celular',{categoria_venda_id:'CV-CEL-REG'},'same-origin']]);
  assert.equal(e.caixa('categoria_venda').textContent,'Regular');assert.equal(e.caixa('categoria_venda').getAttribute('data-p2-obrigatorio'),'ok');
  assert.equal(e.notice(),'Categoria de venda de z2813: Regular.');assert.equal(e.document.querySelector('[data-p2-menu-box]'),null);
  // Desmarcar a marcada deixa vazio.
  await e.abrir('categoria_venda');assert.deepEqual(e.opcoes('categoria_venda').filter(([,on])=>on),[['Regular',true]]);
  await e.marcar('categoria_venda','Regular');
  assert.deepEqual(e.calls.filter(c=>c.method==='PUT').at(-1).body,{categoria_venda_id:null});
  assert.equal(e.caixa('categoria_venda').textContent,'—');assert.equal(e.notice(),'z2813 ficou sem categoria de venda.');
  // O DaVinci recusa: volta ao que era e mostra o motivo.
  e.box.vendaRecusa={status:400,body:{detail:{code:'categoria_venda_invalida',message:'A categoria de venda Robusto está inativa: escolha outra.'}}};
  await e.abrir('categoria_venda');await e.marcar('categoria_venda','Robusto');
  assert.equal(e.caixa('categoria_venda').textContent,'—');assert.equal(e.notice(),'A categoria de venda Robusto está inativa: escolha outra.');
  // Nunca o preço da linha nem o ERP.
  assert.equal(e.mine('/api/pricing/products/').length,0);assert.deepEqual(e.requests,[]);
});

test('M-143: the cost center decides the table — Mala lists the Mala categories; switching to Eletro erases the stored one and shows the DaVinci warning; a center without table or no center locks it; a stored one from another table counts as empty',async()=>{
  const e=await menusEditor(z2813(),{rules:regrasZ2813()});
  await e.abrir('centro_custo');await e.marcar('centro_custo','Mala');
  assert.equal(e.notice(),'Centro de custo de z2813: Mala.');
  assert.equal(e.caixa('categoria_venda').title,'Categorias de Contas Mala (pelo centro de custo Mala).\nObrigatório. Sem linha na Tabela de Preços, fica guardada no produto.');
  await e.abrir('categoria_venda');
  assert.deepEqual(e.opcoes('categoria_venda'),[['Acessórios',false],['frasqueira',false],['mala bordo',false],['mala despacho',false]]);
  await e.marcar('categoria_venda','mala despacho');
  assert.deepEqual(e.calls.filter(c=>c.method==='PUT').at(-1).body,{categoria_venda_id:'CV-MAL-DES'});assert.equal(e.caixa('categoria_venda').textContent,'mala despacho');
  // Trocar para Eletro: o mesmo PUT do centro apaga a guardada e a tela mostra o aviso.
  await e.abrir('centro_custo');await e.marcar('centro_custo','Eletro');
  assert.deepEqual(e.calls.filter(c=>c.method==='PUT').at(-1).body,{centro_custo_id:'ELE'});
  assert.equal(e.notice(),'Centro de custo de z2813: Eletro. A categoria de venda "mala despacho" era de Contas Mala e foi apagada. Escolha a nova.');
  assert.equal(e.caixa('categoria_venda').textContent,'—');assert.match(e.caixa('categoria_venda').title,/^Categorias de Contas Eletro \(pelo centro de custo Eletro\)\./);
  // Centro sem tabela de contas: travada, "—", com a nota.
  await e.abrir('centro_custo');await e.marcar('centro_custo','Brinquedos');
  assert.equal(e.caixa('categoria_venda').disabled,true);assert.equal(e.caixa('categoria_venda').textContent,'—');
  assert.equal(e.caixa('categoria_venda').title,'O centro de custo Brinquedos não tem tabela de contas: sem categorias de venda para escolher.\nObrigatório. Sem linha na Tabela de Preços, fica guardada no produto.');
  e.caixa('categoria_venda').click();await ticks();assert.equal(e.document.querySelector('[data-p2-menu-box]'),null);
  // Sem centro (nem herdado): travada, "Escolha primeiro o centro de custo."
  const s=await menusEditor(z2813({category:{version:1,path:[]}}),{rules:regrasZ2813({centro_custo_herdado:null,centro_custo_origem:null})});
  assert.equal(s.caixa('categoria_venda').disabled,true);assert.match(s.caixa('categoria_venda').title,/^Escolha primeiro o centro de custo\./);
  // A guardada de outra tabela (o centro herdado mudou por fora): conta como vazia, sem ser apagada.
  const o=await menusEditor(z2813(),{rules:regrasZ2813({categoria_venda_id:'CV-MAL-DES'})});
  assert.equal(o.caixa('categoria_venda').textContent,'—');assert.equal(o.caixa('categoria_venda').getAttribute('data-p2-obrigatorio'),'vazio');
  assert.match(o.caixa('categoria_venda').title,/A guardada no produto \(mala despacho, de Contas Mala\) não é da tabela de contas do centro de custo de agora: conta como vazia\./);
  assert.equal(o.data.categoria_venda_id,'CV-MAL-DES');
  // Com linha e o centro de outro departamento (dg115.ci com centro Mala): travada com a da linha e a nota.
  const t=await menusEditor(dg115M125(),{rules:regrasDg115M125Base({centro_custo_id:'MAL',centro_custo:'Mala'})});
  assert.equal(t.caixa('categoria_venda').textContent,'Regular');assert.equal(t.caixa('categoria_venda').disabled,true);
  assert.equal(t.caixa('categoria_venda').title,'A linha da Tabela de Preços é do Celular: a categoria de venda é a da linha. Para mudar, volte o centro de custo para Celular.');
  // Com linha, trocar o centro não apaga nada (nem aviso).
  await t.abrir('centro_custo');await t.marcar('centro_custo','Mala');assert.doesNotMatch(t.notice(),/apagada/);
});

// M-251 (02/12/2026): "Produto modelo fabricante" no cadastro (1ª linha, entre Produto modelo e Cor) e
// "Fotos medidas" como a 4ª caixa de Características. O DaVinci de mentira faz o que o servidor da M-250
// faz (routers/produto_regras._produto_modelo_fabricante): guarda pelo código sem a tag (sku_base), sem os
// espaços das pontas; vazio, só espaços ou null apagam; mais de 60 letras ou o que não é texto recusa.
const MSG_FABRICANTE_60='O texto pode ter até 60 letras.';
function fabricanteComoServidor(v){
  if(v===null)return {v:null};
  if(typeof v!=='string')return {erro:'O Produto modelo fabricante precisa ser um texto.'};
  const t=v.trim();if(!t)return {v:null};
  return [...t].length>60?{erro:MSG_FABRICANTE_60}:{v:t};
}
// `regras` = as respostas do GET por código; `guardado` = o produto_modelo_fabricante por sku_base;
// `semChave` = o DaVinci de antes (o GET sem a chave). `srv.segurar` segura a resposta do próximo PUT;
// `srv.segurarGet` a do próximo GET; `srv.recusa` = a recusa do próximo PUT.
async function fabricanteEditor(products,{regras,guardado={},midias={},consulta,status=200,semChave=false,abrir}={}){
  products=Array.isArray(products)?products:[products];
  const ctx=await setup({products,categories:categoriasM73,...(consulta?{consulta}:{})});
  const w=ctx.dom.window,calls=[],posted=[],srv={recusa:null,segurar:null,segurarGet:null};w.HTMLElement.prototype.scrollIntoView=()=>{};
  const parent={postMessage:(m,origin)=>posted.push([JSON.parse(JSON.stringify(m)),origin])};
  Object.defineProperty(w,'parent',{configurable:true,get:()=>parent});w.document.body.classList.add('embedded');
  const banco={...guardado},plain=w.fetch;
  const reply=(st,body)=>({ok:st<400,status:st,json:async()=>JSON.parse(JSON.stringify(body??null))});
  const resposta=sku=>{const r=comoServidorM142(regras[sku]);if(!semChave)r.produto_modelo_fabricante=banco[r.sku_base]??null;return r;};
  w.fetch=async(url,options={})=>{
    url=String(url);const path=url.split('?')[0],method=options.method||'GET',body=options.body?JSON.parse(options.body):undefined;
    if(path==='/api/produto-regras/lista')return reply(404,{});
    if(!['/api/produto-regras/','/api/produto-midias/','/api/pricing/mega/products/'].some(p=>path.startsWith(p)))return plain(url,options);
    calls.push({url,path,method,body,credentials:options.credentials});
    const sku=decodeURIComponent(path.split('/').at(-1));
    if(path.startsWith('/api/produto-midias/'))return midias[sku]?reply(200,midias[sku]):reply(503,{});
    if(path.startsWith('/api/pricing/mega/products/'))return reply(404,{});
    if(status>=400||!regras[sku])return reply(status>=400?status:503,{});
    if(method==='PUT'){
      if(srv.segurar){const h=srv.segurar;srv.segurar=null;await h;}
      if(srv.recusa){const r=srv.recusa;srv.recusa=null;return reply(r.status,r.body);}
      if('produto_modelo_fabricante' in body){
        const r=fabricanteComoServidor(body.produto_modelo_fabricante);
        if(r.erro)return reply(400,{detail:{code:'produto_modelo_fabricante_invalido',message:r.erro}});
        banco[regras[sku].sku_base]=r.v;
      }
    }else if(srv.segurarGet){const h=srv.segurarGet;srv.segurarGet=null;await h;}
    return reply(200,resposta(sku));
  };
  const d=ctx.document,cell=campo=>d.querySelector(`[data-campo=${campo}]`);
  const abre=async sku=>{d.querySelector('#product-edit-cancel')?.click();d.querySelector('nav [data-page=products]').click();d.querySelector(`[data-edit-product="${sku}"]`).click();await ticks();};
  await abre(abrir||products[0].sku);
  const change=async(el,value)=>{el.value=value;el.dispatchEvent(new w.Event('change',{bubbles:true}));await ticks();};
  const key=(el,k)=>{const ev=new w.KeyboardEvent('keydown',{key:k,bubbles:true,cancelable:true});el.dispatchEvent(ev);return ev;};
  return {...ctx,w,calls,srv,banco,posted,cell,abre,change,key,caixa:()=>cell('produto_modelo_fabricante').querySelector('input'),rotulo:()=>cell('produto_modelo_fabricante').querySelector('label'),
    notice:()=>d.getElementById('notice').textContent,erro:()=>d.getElementById('notice').classList.contains('error'),puts:()=>calls.filter(c=>c.method==='PUT').map(c=>[c.url,c.body])};
}
// Os exemplos do pedido (02/12/2026): b001.8 (Mala Lisa M2 tamanho 8 - Branca, Produto modelo "M2 Lisa",
// china.modelo "DT-LG014") e z2826 (Uranyx C3 16.128, sem centro de custo e sem modelo da China).
const b0018=(extra={})=>fullProduct({sku:'b001.8',name:'Mala Lisa M2 tamanho 8 - Branca (DT - DTLG014 - DT16)',category:{version:1,id:'c1',path:[{name:'Malas'}]},price_table:null,...extra});
const regrasB0018=(extra={})=>({...regrasVazias,sku:'b001.8',sku_base:'b001.8',centro_custo_id:null,centro_custo:null,centro_custo_herdado:{id:'MAL',nome:'Mala'},centro_custo_origem:'da categoria Malas',linha:null,produto_modelo_id:'MD-M2',produto_modelo:'M2 Lisa',produto_modelo_centro_custo_id:'MAL',produto_modelo_centro_custo:'Mala',china:{modelo:'DT-LG014',cor:'DT16',fornecedor:'DT Luggage'},...extra});
const z2826=(extra={})=>fullProduct({sku:'z2826',name:'Uranyx C3 16.128',category:{version:1,id:'c3',path:[{name:'Celular'}]},price_table:null,...extra});
const regrasZ2826=(extra={})=>({...regrasVazias,sku:'z2826',sku_base:'z2826',centro_custo_id:null,centro_custo:null,centro_custo_herdado:null,centro_custo_origem:null,linha:null,china:null,...extra});
const fabricanteRegras=()=>({'b001.8':regrasB0018(),'z2826':regrasZ2826()});

test('M-251: b001.8 — "Produto modelo fabricante" between Produto modelo and Cor, typable also in modo Consulta; empty shows DT-LG014 in grey and leaving without typing saves nothing; Enter saves once without the cadastro; no change sends nothing; typed equal to the suggestion counts; Esc; blank erases and the grey comes back',async()=>{
  const e=await fabricanteEditor(b0018(),{regras:fabricanteRegras(),consulta:{active:true}});
  const d=e.document;
  assert.ok(d.querySelector('#product-edit-form.read-only'));
  assert.deepEqual(linha1(d),['nome','composicao','produto_modelo','produto_modelo_fabricante','cor','formato','codigo','situacao']);
  assert.equal(e.cell('produto_modelo').querySelector('[data-p2-menu]').textContent,'M2 Lisa');
  const label=e.rotulo(),i=e.caixa();
  assert.equal(label.firstChild.textContent,'Produto modelo fabricante','sem asterisco');assert.ok(label.classList.contains('p2-regra'));
  assert.deepEqual([i.value,i.placeholder,i.disabled,i.readOnly,i.name,i.maxLength,i.type,i.getAttribute('aria-label'),i.hasAttribute('data-p2-obrigatorio')],['','DT-LG014',false,false,'',60,'text','Produto modelo fabricante',false]);
  assert.equal(i.title,'Vale para o código b001.8 em todas as tags. Em branco, mostra em cinza o modelo da Importação (só sugestão: não grava).');assert.equal(label.title,i.title);
  // Branca e digitável no modo Consulta (vence a trava geral do formulário), como o Modelo e o EAN; o cinza é o placeholder.
  withRealCss(d);const css=e.w.getComputedStyle(i);
  assert.deepEqual([css.pointerEvents,css.backgroundColor],['auto','rgb(255, 255, 255)']);
  // A sugestão não grava: sair sem digitar (ou só com espaços) não manda nada.
  await e.change(e.caixa(),'');await e.change(e.caixa(),'   ');
  assert.deepEqual(e.puts(),[]);assert.equal(e.caixa().value,'');assert.equal(e.caixa().placeholder,'DT-LG014');
  // Enter sai da caixa sem enviar o formulário; grava UMA vez (o "change" do Enter e o da saída da caixa).
  e.caixa().value=' DT-LG014 B ';
  assert.equal(e.key(e.caixa(),'Enter').defaultPrevented,true);
  const caixa=e.caixa();caixa.dispatchEvent(new e.w.Event('change',{bubbles:true}));caixa.dispatchEvent(new e.w.Event('change',{bubbles:true}));await ticks();
  assert.deepEqual(e.puts(),[['/api/produto-regras/b001.8?categoria=Malas',{produto_modelo_fabricante:'DT-LG014 B'}]]);
  assert.equal(e.calls.find(c=>c.method==='PUT').credentials,'same-origin');
  assert.equal(e.caixa().value,'DT-LG014 B');assert.equal(e.notice(),'Produto modelo fabricante de b001.8: DT-LG014 B.');assert.equal(e.erro(),false);
  await e.change(e.caixa(),'DT-LG014 B');assert.equal(e.puts().length,1,'gravado: o change que sobrou não grava de novo');
  // Sem mudança (fora os espaços das pontas): nada é enviado.
  await e.change(e.caixa(),'  DT-LG014 B ');
  assert.equal(e.puts().length,1);assert.equal(e.caixa().value,'DT-LG014 B');
  // Esc volta ao guardado sem chamar o DaVinci.
  e.caixa().value='outro';e.key(e.caixa(),'Escape');
  assert.equal(e.caixa().value,'DT-LG014 B');assert.equal(e.puts().length,1);
  // O digitado vale por cima, mesmo igual à sugestão.
  await e.change(e.caixa(),'DT-LG014');
  assert.deepEqual(e.puts().at(-1),['/api/produto-regras/b001.8?categoria=Malas',{produto_modelo_fabricante:'DT-LG014'}]);
  assert.equal(e.caixa().value,'DT-LG014');assert.equal(e.notice(),'Produto modelo fabricante de b001.8: DT-LG014.');
  // Apagar tudo manda null e o cinza volta.
  await e.change(e.caixa(),' ');
  assert.deepEqual(e.puts().at(-1)[1],{produto_modelo_fabricante:null});assert.equal(e.banco['b001.8'],null);
  assert.deepEqual([e.caixa().value,e.caixa().placeholder],['','DT-LG014']);
  assert.equal(e.notice(),'Produto modelo fabricante de b001.8 apagado.');
  // Grava à parte: o cadastro não fica "sujo" e nada vai ao ERP.
  assert.equal(mudouM362(e),false);assert.deepEqual(e.requests,[]);
  // Fora do modo Consulta: o "Salvar produto" não leva o campo.
  const f=await fabricanteEditor(b0018(),{regras:fabricanteRegras()});
  await f.change(f.caixa(),'DT-LG014 B');
  fecharCadastro(f.document,{mexe:true});await ticks();
  assert.deepEqual(f.requests.map(r=>r.kind),['product.update']);
  for(const k of ['produto_modelo_fabricante','china','model'])assert.equal(k in f.requests[0].payload.data,false,k);
  assert.equal(f.puts().length,1);
});

test('M-251: z2826 (Uranyx C3, without cost center) — white empty box without suggestion that saves anyway (it does not depend on the cost center); Fotos medidas is the 4th box of Características with "+ Adicionar"; quotes and < saved and shown as text',async()=>{
  const e=await fabricanteEditor(z2826(),{regras:fabricanteRegras(),midias:{z2826:midiasM126('z2826','z2826')}});
  const d=e.document;
  assert.deepEqual([e.caixa().value,e.caixa().placeholder,e.caixa().disabled],['','',false]);
  assert.equal(e.caixa().title,'Vale para o código z2826 em todas as tags.');
  // Composição e Produto modelo travam sem centro; esta caixa, não.
  for(const c of ['composicao','produto_modelo'])assert.equal(e.cell(c).querySelector('[data-p2-menu]').disabled,true,c);
  await e.change(e.caixa(),'C3 16.128');
  assert.deepEqual(e.puts(),[['/api/produto-regras/z2826?categoria=Celular',{produto_modelo_fabricante:'C3 16.128'}]]);
  assert.equal(e.notice(),'Produto modelo fabricante de z2826: C3 16.128.');
  // Aspas e "<" vão como digitados e voltam como texto (nada vira HTML).
  const texto='Modelo "X" <b>1</b> & \'2\'';
  await e.change(e.caixa(),texto);
  assert.deepEqual(e.puts().at(-1)[1],{produto_modelo_fabricante:texto});
  assert.equal(e.caixa().value,texto);assert.equal(e.cell('produto_modelo_fabricante').querySelector('b'),null);
  assert.equal(e.notice(),`Produto modelo fabricante de z2826: ${texto}.`);
  // Fotos medidas: a 4ª caixa de Características, "+ Adicionar", e abre a janela pelo código.
  const mk=d.querySelector('[data-product-section=characteristics] .product-group[data-grupo=marketing]>.product-group-cells');
  assert.deepEqual([...mk.children].map(c=>[c.dataset.campo,c.querySelector('label').firstChild.textContent,c.querySelector('label').className]),[['fotos','Fotos','p2-midia-cell'],['embalagem','Embalagem','p2-midia-cell'],['fotos_salvado','Fotos salvado','p2-midia-cell'],['fotos_medidas','Fotos medidas','p2-midia-cell']]);
  const medidas=e.cell('fotos_medidas').querySelector('.p2-midia');
  assert.deepEqual([medidas.tagName,medidas.textContent,medidas.classList.contains('is-vazio')],['BUTTON','+ Adicionar',true]);
  medidas.click();assert.deepEqual(e.posted.at(-1)[0],{tipo:'erp-abrir-midias',sku:'z2826',quadro:'medidas'});
  assert.equal(d.querySelector('.product-head [data-campo=fotos_medidas]'),null,'fora da linha do título DIMENSÕES');
  assert.deepEqual([...d.querySelector('.product-group[data-grupo=dimensoes]>.product-group-head').children].map(c=>c.textContent),['DIMENSÕES']);
});

test('M-251: locks like the Produto modelo — who is not admin, loading, without the DaVinci; an old DaVinci without the key locks without error; a refusal shows the DaVinci message and the box goes back to the stored value',async()=>{
  // Quem não é administrador: travada (fundo cinza), com a dica também no rótulo; o cinza da sugestão continua.
  const v=await fabricanteEditor(b0018(),{regras:{'b001.8':regrasB0018({pode_editar:false})},guardado:{'b001.8':'DT-LG014 B'},consulta:{active:true}});
  assert.deepEqual([v.caixa().value,v.caixa().disabled,v.caixa().placeholder],['DT-LG014 B',true,'DT-LG014']);
  assert.equal(v.caixa().title,'Vale para o código b001.8 em todas as tags. Em branco, mostra em cinza o modelo da Importação (só sugestão: não grava).\nSó o administrador altera.');
  assert.equal(v.rotulo().title,v.caixa().title);
  withRealCss(v.document);assert.equal(v.w.getComputedStyle(v.caixa()).backgroundColor,'rgb(246, 247, 249)');
  await v.change(v.caixa(),'outro');assert.deepEqual(v.puts(),[]);
  // Carregando: travada, "…" em cinza e a dica do Produto modelo; quando chega, destrava.
  let solta;const c=await fabricanteEditor([z2826(),b0018()],{regras:fabricanteRegras()});
  c.srv.segurarGet=new Promise(r=>{solta=r;});await c.abre('b001.8');
  assert.deepEqual([c.caixa().disabled,c.caixa().placeholder,c.caixa().title],[true,'…','Carregando…']);
  assert.equal(c.cell('produto_modelo').querySelector('[data-p2-menu]').disabled,true);
  solta();await ticks();
  assert.deepEqual([c.caixa().disabled,c.caixa().placeholder],[false,'DT-LG014']);
  // Sem ler do DaVinci: travada, com a frase de sempre.
  const off=await fabricanteEditor(b0018(),{regras:fabricanteRegras(),status:503});
  assert.deepEqual([off.caixa().disabled,off.caixa().value,off.caixa().placeholder,off.caixa().title],[true,'','','Não consegui ler do DaVinci agora. Feche e abra o produto de novo.']);
  await off.change(off.caixa(),'x');assert.deepEqual(off.puts(),[]);
  // DaVinci de antes (GET sem a chave): travada, sem erro e sem dica.
  const velho=await fabricanteEditor(b0018(),{regras:fabricanteRegras(),semChave:true});
  assert.deepEqual([velho.caixa().disabled,velho.caixa().value,velho.caixa().placeholder,velho.caixa().title],[true,'','','']);
  assert.equal(velho.erro(),false);await velho.change(velho.caixa(),'x');assert.deepEqual(velho.puts(),[]);
  // A recusa do DaVinci: a mensagem dele, em vermelho, e a caixa volta ao guardado.
  const e=await fabricanteEditor(b0018(),{regras:fabricanteRegras(),guardado:{'b001.8':'DT-LG014 B'}});
  await e.change(e.caixa(),'x'.repeat(61));
  assert.deepEqual(e.puts().at(-1)[1],{produto_modelo_fabricante:'x'.repeat(61)});
  assert.equal(e.notice(),MSG_FABRICANTE_60);assert.ok(e.erro());assert.equal(e.caixa().value,'DT-LG014 B');assert.equal(e.banco['b001.8'],'DT-LG014 B');
  e.srv.recusa={status:403,body:{detail:'Só administradores podem fazer isso.'}};
  await e.change(e.caixa(),'novo');
  assert.equal(e.notice(),'Só administradores podem fazer isso.');assert.ok(e.erro());assert.equal(e.caixa().value,'DT-LG014 B');
  // 60 letras grava.
  await e.change(e.caixa(),'y'.repeat(60));assert.equal(e.caixa().value,'y'.repeat(60));assert.equal(e.erro(),false);
});

test('M-251: a late answer of another product does not touch the open one; the value is by the code without the tag (dg115.ci = dg115.sp) and comes back when reopening; the kit has its own; a service shows the box but not Fotos medidas',async()=>{
  const dg115sp=dg115({sku:'dg115.sp'}),regras={...fabricanteRegras(),'dg115.ci':regrasDg115(),'dg115.sp':regrasDg115({sku:'dg115.sp'}),'dg019.ra+a020.ra':regrasUranyx(),'dg019.ra':regrasUranyx({sku:'dg019.ra',sku_base:'dg019'})};
  const e=await fabricanteEditor([dg115(),dg115sp,b0018(),kitUranyx(),fullProduct({sku:'dg019.ra',name:'Uranyx F105 12.64 - Preto',category:{version:1,id:'c3',path:[{name:'Celular'}]},price_table:null})],{regras});
  // A resposta do dg115.ci chega depois de abrir o b001.8: o b001.8 não muda.
  let solta;e.srv.segurar=new Promise(r=>{solta=r;});
  e.caixa().value='C3 16.128';e.caixa().dispatchEvent(new e.w.Event('change',{bubbles:true}));await ticks();
  assert.equal(e.caixa().getAttribute('aria-busy'),'true');
  // M-362: o Fechar espera a gravação; pelo link, o outro abre na hora.
  e.dom.window.__erp("openProductBySku('b001.8')");await ticks();
  assert.deepEqual([e.caixa().value,e.caixa().placeholder,e.caixa().disabled,e.caixa().hasAttribute('aria-busy')],['','DT-LG014',false,false]);
  solta();await ticks();
  assert.deepEqual([e.caixa().value,e.caixa().placeholder,e.caixa().disabled],['','DT-LG014',false]);
  assert.equal(e.banco.dg115,'C3 16.128');
  // Pelo código sem a tag: o dg115.sp mostra o do dg115.ci; reabrir o dg115.ci também.
  await e.abre('dg115.sp');assert.equal(e.caixa().value,'C3 16.128');
  assert.match(e.caixa().title,/^Vale para o código dg115 em todas as tags\.$/);
  await e.abre('dg115.ci');assert.equal(e.caixa().value,'C3 16.128');
  // O kit tem o seu (a chave do kit, pelo código dele) e não muda a peça.
  await e.abre('dg019.ra+a020.ra');assert.equal(e.caixa().value,'');
  await e.change(e.caixa(),'F105 kit');
  assert.deepEqual(e.puts().at(-1),['/api/produto-regras/dg019.ra%2Ba020.ra?linha=L19&categoria=Celular+Kit',{produto_modelo_fabricante:'F105 kit'}]);
  assert.equal(e.banco['dg019+a020'],'F105 kit');
  await e.abre('dg019.ra');assert.equal(e.caixa().value,'');
  // Serviço: a caixa aparece (todo tipo de produto); Fotos medidas não, Fotos salvado sim.
  const srv=await fabricanteEditor(fullProduct({sku:'srv.1',name:'Conserto',kind:'service',price_table:null}),{regras:{'srv.1':{...regrasVazias,sku:'srv.1',sku_base:'srv.1'}},midias:{'srv.1':midiasM126('srv.1','srv.1')}});
  assert.ok(srv.caixa());assert.equal(srv.caixa().disabled,false);
  assert.equal(srv.document.querySelector('[data-campo=fotos_medidas]'),null);
  assert.ok(srv.document.querySelector('[data-product-section=characteristics] [data-campo=fotos_salvado] .p2-midia'));
});

// M-276 (02/12/2026): o NCM digitado no grupo VENDA, entre Condição de venda e DUIMP padrão (que passa a
// 1 coluna). O DaVinci de mentira faz o que o servidor da M-273 faz (GET/PUT /api/produto-regras, chave
// ncm): guarda os 8 algarismos pelo código sem a tag (sku_base; o kit tem o seu); o PUT tira pontos,
// espaços e hífens, aceita 8 algarismos não todos zero, ""/null apagam, o resto é recusado com 422 e a
// mensagem do pedido (nada gravado); sem a chave, o NCM fica; só o administrador grava.
const MSG_NCM='NCM inválido: use os 8 números, com ou sem pontos (ex.: 8517.13.00). Nada foi gravado.';
const FIM_NCM='O digitado vale para o código dg053 em todas as tags. A nota só usa este NCM nos faturadores liberados para isso.';
function ncmComoServidor(v){
  if(v===null)return {v:null};
  if(typeof v!=='string')return {erro:MSG_NCM};
  const t=v.replace(/[.\s-]/g,'');if(!t)return {v:null};
  return /^[0-9]{8}$/.test(t)&&!/^0+$/.test(t)?{v:t}:{erro:MSG_NCM};
}
// `regras` = as respostas do GET por código; `guardado` = o ncm por sku_base; `semChave` = o DaVinci de
// antes (o GET sem a chave ncm). `srv.segurar` segura a resposta do próximo PUT; `srv.segurarGet` a do
// próximo GET; `srv.recusa` = a recusa do próximo PUT.
async function ncmEditor(products,{regras,guardado={},consulta,status=200,semChave=false,abrir}={}){
  products=Array.isArray(products)?products:[products];
  const ctx=await setup({products,categories:categoriasM73,...(consulta?{consulta}:{})});
  const w=ctx.dom.window,calls=[],srv={recusa:null,segurar:null,segurarGet:null};w.HTMLElement.prototype.scrollIntoView=()=>{};
  const banco={...guardado},duimps={},plain=w.fetch;
  const reply=(st,body)=>({ok:st<400,status:st,json:async()=>JSON.parse(JSON.stringify(body??null))});
  const resposta=sku=>{
    const r=comoServidorM142(regras[sku]);
    if(r.sku_base in duimps)r.duimp_padrao=duimps[r.sku_base];
    if(!semChave)r.ncm=banco[r.sku_base]??null;
    return r;
  };
  w.fetch=async(url,options={})=>{
    url=String(url);const path=url.split('?')[0],method=options.method||'GET',body=options.body?JSON.parse(options.body):undefined;
    if(path==='/api/produto-regras/lista')return reply(404,{});
    if(!path.startsWith('/api/produto-regras/'))return plain(url,options);
    calls.push({url,path,method,body,credentials:options.credentials});
    const sku=decodeURIComponent(path.split('/').at(-1));
    if(status>=400||!regras[sku])return reply(status>=400?status:503,{});
    if(method==='PUT'){
      if(srv.segurar){const h=srv.segurar;srv.segurar=null;await h;}
      if(srv.recusa){const r=srv.recusa;srv.recusa=null;return reply(r.status,r.body);}
      if(!regras[sku].pode_editar)return reply(403,{detail:'Só administradores podem fazer isso.'});
      const base=regras[sku].sku_base;
      if('ncm' in body){
        const r=ncmComoServidor(body.ncm);
        if(r.erro)return reply(422,{detail:{code:'ncm_invalido',message:r.erro}});
        banco[base]=r.v;
      }
      if('duimp_padrao' in body)duimps[base]=body.duimp_padrao;
    }else if(srv.segurarGet){const h=srv.segurarGet;srv.segurarGet=null;await h;}
    return reply(200,resposta(sku));
  };
  const d=ctx.document,cell=campo=>d.querySelector(`[data-campo=${campo}]`);
  const abre=async sku=>{d.querySelector('#product-edit-cancel')?.click();d.querySelector('nav [data-page=products]').click();d.querySelector(`[data-edit-product="${sku}"]`).click();await ticks();};
  await abre(abrir||products[0].sku);
  const change=async(el,value)=>{el.value=value;el.dispatchEvent(new w.Event('change',{bubbles:true}));await ticks();};
  const key=(el,k)=>{const ev=new w.KeyboardEvent('keydown',{key:k,bubbles:true,cancelable:true});el.dispatchEvent(ev);return ev;};
  return {...ctx,w,calls,srv,banco,duimps,cell,abre,change,key,caixa:()=>cell('ncm').querySelector('input'),rotulo:()=>cell('ncm').querySelector('label'),duimp:()=>cell('duimp_padrao').querySelector('input'),
    notice:()=>d.getElementById('notice').textContent,erro:()=>d.getElementById('notice').classList.contains('error'),puts:()=>calls.filter(c=>c.method==='PUT').map(c=>[c.url,c.body])};
}
// Os exemplos do pedido (02/12/2026): dg053.ci (cadastro fiscal 9503.00.80; depois da carga, 8517.13.00) e
// o kit dg115.sp+a003.sp+a004.sp (sem NCM no cadastro fiscal: em branco, sem cinza).
const DUIMP_DG053='produto importado duimp 26BR0001329175-1 e 26BR0001193241-5';
const fiscalNcm=ncm=>({version:3,data:{origin:'1',ncm,cest:'',item_type:'00'}});
const dg053ci=(extra={})=>fullProduct({sku:'dg053.ci',name:'Uranyx A17 Pro Max 12.128 - Preto',category:{version:1,id:'c3',path:[{name:'Celular'}]},price_table:null,tax:fiscalNcm('95030080'),...extra});
const regrasDg053=(extra={})=>({...regrasVazias,sku:'dg053.ci',sku_base:'dg053',centro_custo_herdado:{id:'CEL',nome:'Celular'},centro_custo_origem:'da categoria Celular',linha:null,...extra});
const pecasDg115=[{sku:'dg115.sp',quantity:'1.000'},{sku:'a003.sp',quantity:'1.000'},{sku:'a004.sp',quantity:'1.000'}];
const kitDg115=(extra={})=>fullProduct({sku:'dg115.sp+a003.sp+a004.sp',name:'Uranyx A17 Pro Max 12.128 - Vermelho + Fone + Capa',kind:'kit',category:{version:1,id:'c2',path:[{name:'Celular Kit'}]},price_table:null,tax:fiscalNcm(''),components:pecasDg115,structure:{version:1,mode:'virtual',components:pecasDg115,expanded:[]},...extra});
const dg115sp=(extra={})=>fullProduct({sku:'dg115.sp',name:'Uranyx A17 Pro Max 12.128 - Vermelho',category:{version:1,id:'c3',path:[{name:'Celular'}]},price_table:null,tax:fiscalNcm('85171300'),...extra});
const ncmRegras=()=>({'dg053.ci':regrasDg053(),'dg053.sp':regrasDg053({sku:'dg053.sp'}),'dg115.sp+a003.sp+a004.sp':regrasDg053({sku:'dg115.sp+a003.sp+a004.sp',sku_base:'dg115+a003+a004'}),'dg115.sp':regrasDg053({sku:'dg115.sp',sku_base:'dg115'})});

test('M-276: dg053.ci — NCM between Condição de venda and DUIMP padrão, typable in modo Consulta; the fiscal NCM 9503.00.80 in grey and leaving without typing saves nothing; Enter saves 8517.13.00 once without the cadastro; with and without dots; no change sends nothing; Esc; blank erases and the grey comes back; typed equal to the grey saves',async()=>{
  const e=await ncmEditor(dg053ci(),{regras:ncmRegras(),consulta:{active:true}});
  const d=e.document;
  assert.ok(d.querySelector('#product-edit-form.read-only'));
  const venda=[...d.querySelectorAll('.product-group[data-grupo=venda]>.product-group-cells>[data-campo]')];
  // M-358 (03/12/2026): sem a Tag de envio e a Prioridade, 8 caixas em VENDA.
  assert.deepEqual(venda.map(c=>c.dataset.campo),['centro_custo','categoria','categoria_venda','condicao','custo','condicao_especial','ncm','duimp_padrao']);
  assert.deepEqual(venda.slice(5).map(c=>c.querySelector('label').firstChild.textContent),['Condição de venda','NCM','DUIMP padrão *']);
  const label=e.rotulo(),i=e.caixa();
  assert.ok(label.classList.contains('p2-regra'));assert.ok(e.cell('ncm').classList.contains('product-head-cell'));
  assert.deepEqual([i.value,i.placeholder,i.disabled,i.readOnly,i.name,i.maxLength,i.type,i.getAttribute('aria-label'),i.hasAttribute('data-p2-obrigatorio'),i.hasAttribute('data-p2-regra')],['','9503.00.80',false,false,'',20,'text','NCM',false,false]);
  assert.equal(i.title,`Em cinza, o NCM do cadastro fiscal (só informa). ${FIM_NCM}`);assert.equal(label.title,i.title);
  // Branca e digitável no modo Consulta (vence a trava geral do formulário), como a DUIMP padrão; o cinza é o placeholder.
  withRealCss(d);const css=e.w.getComputedStyle(i);
  assert.deepEqual([css.pointerEvents,css.backgroundColor],['auto','rgb(255, 255, 255)']);
  // O cinza só informa: sair sem digitar (ou só com espaços) não manda nada.
  await e.change(e.caixa(),'');await e.change(e.caixa(),'   ');
  assert.deepEqual(e.puts(),[]);assert.deepEqual([e.caixa().value,e.caixa().placeholder],['','9503.00.80']);
  // Enter sai da caixa sem enviar o formulário; grava UMA vez (o "change" do Enter e o da saída da caixa).
  e.caixa().value=' 8517.13.00 ';
  assert.equal(e.key(e.caixa(),'Enter').defaultPrevented,true);
  const caixa=e.caixa();caixa.dispatchEvent(new e.w.Event('change',{bubbles:true}));caixa.dispatchEvent(new e.w.Event('change',{bubbles:true}));await ticks();
  assert.deepEqual(e.puts(),[['/api/produto-regras/dg053.ci?categoria=Celular',{ncm:'85171300'}]]);
  assert.equal(e.calls.find(c=>c.method==='PUT').credentials,'same-origin');
  assert.equal(e.banco.dg053,'85171300');
  assert.equal(e.caixa().value,'8517.13.00');assert.equal(e.notice(),'NCM de dg053: 8517.13.00.');assert.equal(e.erro(),false);
  assert.equal(e.caixa().title,`Guardado neste produto. Em branco apaga. ${FIM_NCM}`);assert.equal(e.rotulo().title,e.caixa().title);
  assert.equal(e.caixa().placeholder,'9503.00.80','o cinza continua atrás do valor');
  // Sem mudança (pontos, espaços e hífens não contam): nada é enviado e a caixa mostra com os pontos.
  for(const igual of ['8517.13.00','85171300','8517.1300',' 8517 13 00 ','8517-13-00']){
    await e.change(e.caixa(),igual);
    assert.equal(e.puts().length,1,igual);assert.equal(e.caixa().value,'8517.13.00',igual);
  }
  // Esc volta ao guardado sem chamar o DaVinci.
  e.caixa().value='9999';e.key(e.caixa(),'Escape');
  assert.equal(e.caixa().value,'8517.13.00');assert.equal(e.puts().length,1);
  // Aceita 85171300, 8517.1300 e 8517.13.00 (e com hífens): vai só com os 8 algarismos.
  await e.change(e.caixa(),'85171231');
  assert.deepEqual(e.puts().at(-1),['/api/produto-regras/dg053.ci?categoria=Celular',{ncm:'85171231'}]);
  assert.equal(e.caixa().value,'8517.12.31');assert.equal(e.notice(),'NCM de dg053: 8517.12.31.');
  await e.change(e.caixa(),'8517.1300');
  assert.deepEqual(e.puts().at(-1)[1],{ncm:'85171300'});assert.equal(e.caixa().value,'8517.13.00');
  await e.change(e.caixa(),'8517-62-77');
  assert.deepEqual(e.puts().at(-1)[1],{ncm:'85176277'});assert.equal(e.caixa().value,'8517.62.77');
  // Apagar tudo manda null e o cinza volta.
  await e.change(e.caixa(),' ');
  assert.deepEqual(e.puts().at(-1)[1],{ncm:null});assert.equal(e.banco.dg053,null);
  assert.deepEqual([e.caixa().value,e.caixa().placeholder],['','9503.00.80']);
  assert.equal(e.notice(),'NCM de dg053 apagado.');
  assert.equal(e.caixa().title,`Em cinza, o NCM do cadastro fiscal (só informa). ${FIM_NCM}`);
  // Já em branco: apagar de novo não manda nada.
  const antes=e.puts().length;await e.change(e.caixa(),'');assert.equal(e.puts().length,antes);
  // Digitar igual ao cinza grava (o cinza só informava).
  await e.change(e.caixa(),'9503.00.80');
  assert.deepEqual(e.puts().at(-1)[1],{ncm:'95030080'});assert.equal(e.banco.dg053,'95030080');
  assert.equal(e.caixa().value,'9503.00.80');assert.equal(e.notice(),'NCM de dg053: 9503.00.80.');
  // Grava à parte: o cadastro não fica "sujo" e nada vai ao ERP (nem o cadastro fiscal).
  assert.equal(mudouM362(e),false);assert.deepEqual(e.requests,[]);
  // Fora do modo Consulta: o "Salvar produto" não leva o NCM nem o cadastro fiscal.
  const f=await ncmEditor(dg053ci(),{regras:ncmRegras()});
  await f.change(f.caixa(),'8517.13.00');
  assert.equal(mudouM362(f),false);
  assert.equal(f.document.querySelector('#product-edit-form [name=tax_ncm]'),null);
  fecharCadastro(f.document,{mexe:true});await ticks();
  assert.deepEqual(f.requests.map(r=>r.kind),['product.update']);
  for(const k of ['ncm','tax','tax_ncm'])assert.equal(k in f.requests[0].payload.data,false,k);
  assert.deepEqual(f.puts(),[['/api/produto-regras/dg053.ci?categoria=Celular',{ncm:'85171300'}]]);
});

test('M-276: an invalid NCM (7 or 9 numbers, a letter, all zeros) is not sent — the box goes back to what it was and the red message; another refusal of the DaVinci shows its message and the box goes back',async()=>{
  const e=await ncmEditor(dg053ci(),{regras:ncmRegras(),guardado:{dg053:'85171300'}});
  assert.equal(e.caixa().value,'8517.13.00');
  for(const errado of ['8517.13.0','8517.13.000','8517130','851713000','8517.13.0A','abc','0000.00.00','00000000','8517/13/00']){
    await e.change(e.caixa(),errado);
    assert.deepEqual(e.puts(),[],errado);
    assert.equal(e.caixa().value,'8517.13.00',errado);assert.equal(e.notice(),MSG_NCM,errado);assert.ok(e.erro(),errado);
  }
  assert.equal(e.banco.dg053,'85171300');
  // Sem nada guardado, a caixa volta a vazia (com o cinza).
  const v=await ncmEditor(dg053ci(),{regras:ncmRegras()});
  await v.change(v.caixa(),'1234');
  assert.deepEqual(v.puts(),[]);assert.deepEqual([v.caixa().value,v.caixa().placeholder],['','9503.00.80']);assert.equal(v.notice(),MSG_NCM);assert.ok(v.erro());
  // A recusa do DaVinci (o mesmo 422 do servidor): a mensagem dele, em vermelho, e a caixa volta ao guardado.
  e.srv.recusa={status:422,body:{detail:{code:'ncm_invalido',message:MSG_NCM}}};
  await e.change(e.caixa(),'8517.13.01');
  assert.deepEqual(e.puts(),[['/api/produto-regras/dg053.ci?categoria=Celular',{ncm:'85171301'}]]);
  assert.equal(e.notice(),MSG_NCM);assert.ok(e.erro());assert.equal(e.caixa().value,'8517.13.00');
  // Outro erro: a mensagem do servidor; sem mensagem, a frase de sempre. A caixa volta.
  e.srv.recusa={status:403,body:{detail:'Só administradores podem fazer isso.'}};
  await e.change(e.caixa(),'8517.13.02');
  assert.equal(e.notice(),'Só administradores podem fazer isso.');assert.ok(e.erro());assert.equal(e.caixa().value,'8517.13.00');
  e.srv.recusa={status:500,body:null};
  await e.change(e.caixa(),'8517.13.03');
  assert.equal(e.notice(),'Não consegui gravar no DaVinci agora. Tente de novo.');assert.ok(e.erro());assert.equal(e.caixa().value,'8517.13.00');
  assert.equal(e.banco.dg053,'85171300');
  // Depois da recusa, grava normalmente.
  await e.change(e.caixa(),'8517.13.04');
  assert.equal(e.banco.dg053,'85171304');assert.equal(e.caixa().value,'8517.13.04');assert.equal(e.erro(),false);
});

test('M-276: locks like the DUIMP padrão — who is not admin, loading, without the DaVinci; an old DaVinci without the key locks without error; the three hints; the box shows even empty',async()=>{
  // Quem não é administrador: travada (fundo cinza), com a dica também no rótulo; o guardado e o cinza continuam.
  const v=await ncmEditor(dg053ci(),{regras:{'dg053.ci':regrasDg053({pode_editar:false})},guardado:{dg053:'85171300'},consulta:{active:true}});
  assert.deepEqual([v.caixa().value,v.caixa().disabled,v.caixa().placeholder],['8517.13.00',true,'9503.00.80']);
  assert.equal(v.caixa().title,`Guardado neste produto. Em branco apaga. ${FIM_NCM}\nSó o administrador altera.`);
  assert.equal(v.rotulo().title,v.caixa().title);
  withRealCss(v.document);assert.equal(v.w.getComputedStyle(v.caixa()).backgroundColor,'rgb(246, 247, 249)');
  await v.change(v.caixa(),'8517.12.31');assert.deepEqual(v.puts(),[]);
  // Carregando: travada, "…" em cinza, sem dica (como a DUIMP padrão); quando chega, destrava.
  let solta;const c=await ncmEditor([dg115sp(),dg053ci()],{regras:ncmRegras()});
  c.srv.segurarGet=new Promise(r=>{solta=r;});await c.abre('dg053.ci');
  assert.deepEqual([c.caixa().disabled,c.caixa().placeholder,c.caixa().title,c.caixa().getAttribute('aria-busy')],[true,'…','','true']);
  assert.equal(c.duimp().disabled,true);assert.equal(c.cell('ncm').matches(':empty'),false);
  solta();await ticks();
  assert.deepEqual([c.caixa().disabled,c.caixa().placeholder,c.caixa().hasAttribute('aria-busy')],[false,'9503.00.80',false]);
  // Sem ler do DaVinci: travada, com a frase de sempre; o cinza do cadastro fiscal não aparece.
  const off=await ncmEditor(dg053ci(),{regras:ncmRegras(),status:503});
  assert.deepEqual([off.caixa().disabled,off.caixa().value,off.caixa().placeholder,off.caixa().title],[true,'','','Não consegui ler do DaVinci agora. Feche e abra o produto de novo.']);
  assert.equal(off.cell('ncm').matches(':empty'),false);
  await off.change(off.caixa(),'8517.13.00');assert.deepEqual(off.puts(),[]);
  // DaVinci de antes (GET sem a chave ncm): travada, sem erro e sem dica.
  const velho=await ncmEditor(dg053ci(),{regras:ncmRegras(),semChave:true});
  assert.deepEqual([velho.caixa().disabled,velho.caixa().value,velho.caixa().placeholder,velho.caixa().title,velho.rotulo().hasAttribute('title')],[true,'','','',false]);
  assert.equal(velho.erro(),false);assert.equal(velho.notice(),'');assert.equal(velho.cell('ncm').matches(':empty'),false);
  await velho.change(velho.caixa(),'8517.13.00');assert.deepEqual(velho.puts(),[]);
  // Sem nada guardado e sem NCM no cadastro fiscal (ou só com 2 números): em branco, sem cinza, "Nada digitado.".
  for(const fiscal of ['','85',null]){
    const n=await ncmEditor(dg053ci({tax:fiscalNcm(fiscal)}),{regras:ncmRegras()});
    assert.deepEqual([n.caixa().value,n.caixa().placeholder,n.caixa().disabled],['','',false],String(fiscal));
    assert.equal(n.caixa().title,`Nada digitado. ${FIM_NCM}`);
  }
  const semTax=await ncmEditor(dg053ci({tax:undefined}),{regras:ncmRegras()});
  assert.deepEqual([semTax.caixa().placeholder,semTax.caixa().title],['',`Nada digitado. ${FIM_NCM}`]);
  // O NCM nunca é obrigatório (sem " *" e sem a marca).
  assert.equal(semTax.caixa().hasAttribute('data-p2-obrigatorio'),false);assert.doesNotMatch(semTax.rotulo().textContent,/\*/);
});

test('M-276: a late answer of another product does not touch the open one; the NCM is by the code without the tag (dg053.ci = dg053.sp) and comes back when reopening; the kit has its own (no grey, nothing from the pieces)',async()=>{
  const e=await ncmEditor([dg053ci(),dg053ci({sku:'dg053.sp',name:'Uranyx A17 Pro Max 12.128 - Preto'}),kitDg115(),dg115sp()],{regras:ncmRegras(),guardado:{dg115:'85171300'}});
  // A resposta do dg053.ci chega depois de abrir o kit: o kit não muda.
  let solta;e.srv.segurar=new Promise(r=>{solta=r;});
  e.caixa().value='8517.13.00';e.caixa().dispatchEvent(new e.w.Event('change',{bubbles:true}));await ticks();
  assert.equal(e.caixa().getAttribute('aria-busy'),'true');
  // M-362: o Fechar espera a gravação; pelo link, o outro abre na hora.
  e.dom.window.__erp("openProductBySku('dg115.sp+a003.sp+a004.sp')");await ticks();
  const kitVazio=['','',false,false];
  const estado=()=>[e.caixa().value,e.caixa().placeholder,e.caixa().disabled,e.caixa().hasAttribute('aria-busy')];
  assert.deepEqual(estado(),kitVazio);
  solta();await ticks();
  assert.deepEqual(estado(),kitVazio);assert.equal(e.banco.dg053,'85171300');
  // O kit: em branco e sem cinza (o cadastro fiscal dele não tem NCM; o da peça dg115.sp não vale aqui).
  assert.equal(e.caixa().title,'Nada digitado. O digitado vale para o código dg115+a003+a004 em todas as tags. A nota só usa este NCM nos faturadores liberados para isso.');
  // Pelo código sem a tag: o dg053.sp mostra o do dg053.ci; reabrir o dg053.ci também.
  await e.abre('dg053.sp');assert.equal(e.caixa().value,'8517.13.00');assert.match(e.caixa().title,/código dg053 em todas as tags/);
  await e.abre('dg053.ci');assert.equal(e.caixa().value,'8517.13.00');
  // A peça dg115.sp tem o dela (e o cinza do cadastro fiscal dela).
  await e.abre('dg115.sp');assert.deepEqual([e.caixa().value,e.caixa().placeholder],['8517.13.00','8517.13.00']);
  // O kit grava o seu, pelo código dele, e não muda a peça.
  await e.abre('dg115.sp+a003.sp+a004.sp');
  await e.change(e.caixa(),'8517.62.77');
  assert.deepEqual(e.puts().at(-1),['/api/produto-regras/dg115.sp%2Ba003.sp%2Ba004.sp?categoria=Celular+Kit',{ncm:'85176277'}]);
  assert.equal(e.banco['dg115+a003+a004'],'85176277');assert.equal(e.notice(),'NCM de dg115+a003+a004: 8517.62.77.');
  await e.abre('dg115.sp');assert.equal(e.caixa().value,'8517.13.00');
  await e.abre('dg115.sp+a003.sp+a004.sp');assert.equal(e.caixa().value,'8517.62.77');
});

test('M-276: DUIMP padrão in one column — the hint starts with the whole text (the stored or the grey) and then the one of today; the rest of the DUIMP does not change; saving one of the two does not redraw the other being typed',async()=>{
  const herdada='celular importado pela duimp 26BR0003333333-3',fim='Vale para o código dg053 em todas as tags.';
  // dg053.ci antes da carga: o cinza (a da categoria de venda).
  const e=await ncmEditor(dg053ci(),{regras:ncmRegras()});
  assert.deepEqual([e.duimp().value,e.duimp().placeholder,e.duimp().maxLength,e.duimp().disabled,e.duimp().name],['',herdada,75,false,'']);
  assert.equal(e.duimp().title,`${herdada}\nEm branco, vai na nota a da categoria de venda: ${herdada}\n${fim}`);
  assert.equal(e.cell('duimp_padrao').querySelector('label').firstChild.textContent,'DUIMP padrão *');
  // Depois da carga: o texto guardado (em letra escura) primeiro; a dica de hoje depois.
  const g=await ncmEditor(dg053ci(),{regras:{'dg053.ci':regrasDg053({duimp_padrao:DUIMP_DG053,duimp_importacao:DUIMP_DG053})},guardado:{dg053:'85171300'}});
  assert.equal(g.duimp().value,DUIMP_DG053);assert.equal(g.caixa().value,'8517.13.00');
  assert.equal(g.duimp().title,`${DUIMP_DG053}\nEm branco, vai na nota a da categoria de venda: ${herdada}\nEste produto tem DUIMP na Importação, que vai na nota no lugar desta: ${DUIMP_DG053}\n${fim}`);
  // Sem texto nenhum: a dica de hoje, igual.
  const s=await ncmEditor(dg053ci(),{regras:{'dg053.ci':regrasDg053({duimp_herdada:null})}});
  assert.equal(s.duimp().title,`Em branco, a nota não leva DUIMP padrão.\n${fim}`);
  // Quem não é administrador: o texto e, no fim, "Só o administrador altera.".
  const v=await ncmEditor(dg053ci(),{regras:{'dg053.ci':regrasDg053({pode_editar:false})}});
  assert.equal(v.duimp().title,`${herdada}\nEm branco, vai na nota a da categoria de venda: ${herdada}\n${fim}\nSó o administrador altera.`);
  // Gravar o NCM não redesenha a DUIMP em que a pessoa já está digitando (nem manda a DUIMP).
  let solta;e.srv.segurar=new Promise(r=>{solta=r;});
  await e.change(e.caixa(),'8517.13.00');
  const duimp=e.duimp();duimp.focus();duimp.value='digitando';
  solta();await ticks();
  assert.equal(e.duimp(),duimp);assert.equal(e.duimp().value,'digitando');assert.equal(e.caixa().value,'8517.13.00');
  assert.deepEqual(e.puts(),[['/api/produto-regras/dg053.ci?categoria=Celular',{ncm:'85171300'}]]);
  // Gravar a DUIMP padrão manda só ela e não muda o NCM; o NCM em que a pessoa está digitando fica.
  e.srv.segurar=new Promise(r=>{solta=r;});
  await e.change(e.duimp(),DUIMP_DG053);
  assert.deepEqual(e.puts().at(-1)[1],{duimp_padrao:DUIMP_DG053});
  const ncm=e.caixa();ncm.focus();ncm.value='8517.12';
  solta();await ticks();
  assert.equal(e.caixa(),ncm);assert.equal(e.caixa().value,'8517.12');assert.equal(e.banco.dg053,'85171300');
  assert.equal(e.duimp().value,DUIMP_DG053);assert.match(e.duimp().title,new RegExp(`^${DUIMP_DG053}\\n`));
  // Sair do NCM sem completar: inválido, volta ao guardado.
  await e.change(e.caixa(),'8517.12');
  assert.equal(e.caixa().value,'8517.13.00');assert.equal(e.notice(),MSG_NCM);assert.equal(e.puts().length,2);
  // Sem foco nele, o NCM acompanha o que o DaVinci devolve ao gravar a DUIMP.
  e.caixa().blur();e.banco.dg053='84713012';
  await e.change(e.duimp(),'outra duimp');
  assert.equal(e.caixa().value,'8471.30.12');
});

test('M-277 (item 4): the DUIMP padrão hint and the "em branco" notice say where the grey comes from by the rule in force — "a da categoria de venda" (the segment, or the DaVinci does not say: as always), "a da Importação" or "a das peças" (M-284: the kit with the pieces\' DUIMPs separated by ", "); another origin: only that it goes on the invoice',async()=>{
  const herdada='celular importado pela duimp 26BR0003333333-3',fim='Vale para o código dg053 em todas as tags.';
  const dica=(e,cinza,de)=>assert.equal(e.duimp().title,`${cinza}\nEm branco, vai na nota${de}: ${cinza}\n${fim}`);
  // Chaves desligadas (o DaVinci diz "Segmento") e DaVinci de antes (sem a origem): a dica de sempre, letra por letra.
  dica(await ncmEditor(dg053ci(),{regras:{'dg053.ci':regrasDg053({duimp_herdada_origem:'Segmento'})}}),herdada,' a da categoria de venda');
  dica(await ncmEditor(dg053ci(),{regras:{'dg053.ci':regrasDg053()}}),herdada,' a da categoria de venda');
  // 1ª chave ligada: o cinza do dg053.ci é o da Importação (o que a nota usa com a caixa em branco).
  const imp=await ncmEditor(dg053ci(),{regras:{'dg053.ci':regrasDg053({duimp_herdada:DUIMP_DG053,duimp_herdada_origem:'Importação'})}});
  assert.equal(imp.duimp().placeholder,DUIMP_DG053);
  dica(imp,DUIMP_DG053,' a da Importação');
  assert.doesNotMatch(imp.duimp().title,/categoria de venda|no lugar desta/);
  // 2ª chave (M-284): o kit com as DUIMPs das peças, a igual uma vez, as diferentes com ", ".
  const pecas='produto importado duimp 26BR0001329175-1 e 26BR0001193241-5, produto importado duimp 26BR0001252270-9';
  const kit=await ncmEditor(dg053ci(),{regras:{'dg053.ci':regrasDg053({duimp_herdada:pecas,duimp_herdada_origem:'Peças'})}});
  assert.equal(kit.duimp().placeholder,pecas);
  dica(kit,pecas,' a das peças');
  // Outra origem (o DaVinci não manda hoje): só que vai na nota, sem atribuir à categoria de venda.
  dica(await ncmEditor(dg053ci(),{regras:{'dg053.ci':regrasDg053({duimp_herdada:DUIMP_DG053,duimp_herdada_origem:'Kit'})}}),DUIMP_DG053,'');
  // O aviso de apagar a DUIMP padrão segue a mesma regra.
  const g=await ncmEditor(dg053ci(),{regras:{'dg053.ci':regrasDg053({duimp_padrao:'a do produto',duimp_herdada:DUIMP_DG053,duimp_herdada_origem:'Importação'})}});
  await g.change(g.duimp(),'');
  assert.deepEqual(g.puts().at(-1)[1],{duimp_padrao:null});
  assert.equal(g.notice(),'DUIMP padrão de dg053 em branco: volta a usar a da Importação.');
  const p=await ncmEditor(dg053ci(),{regras:{'dg053.ci':regrasDg053({duimp_padrao:'a do produto',duimp_herdada:pecas,duimp_herdada_origem:'Peças'})}});
  await p.change(p.duimp(),'');
  assert.equal(p.notice(),'DUIMP padrão de dg053 em branco: volta a usar a das peças.');
  const k=await ncmEditor(dg053ci(),{regras:{'dg053.ci':regrasDg053({duimp_padrao:'a do produto',duimp_herdada:DUIMP_DG053,duimp_herdada_origem:'Kit'})}});
  await k.change(k.duimp(),'');
  assert.equal(k.notice(),'DUIMP padrão de dg053 em branco: volta a usar a que está em cinza.');
  const s=await ncmEditor(dg053ci(),{regras:{'dg053.ci':regrasDg053({duimp_padrao:'a do produto',duimp_herdada_origem:'Segmento'})}});
  await s.change(s.duimp(),'');
  assert.equal(s.notice(),'DUIMP padrão de dg053 em branco: volta a usar a da categoria de venda.');
});

test('product editing sends metadata with the current version and preserves GTIN as text',async()=>{
  const p={sku:'demo.aparelho',name:'Aparelho',kind:'simple',components:[],balances:[],price:'10',cost_price:'5',details:{version:7,unit:'UN',status:'active',gtin:'012345678905',gtin_tax:''}};
  const {dom,document:d,requests}=await setup({products:[p]});
  dom.window.HTMLElement.prototype.scrollIntoView=()=>{};
  d.querySelector('nav [data-page=products]').click();
  d.querySelector('[data-edit-product]').click();
  const form=d.querySelector('#product-edit-form');
  form.querySelector('[name=name]').value='Aparelho novo';
  fecharCadastro(d);await ticks();
  assert.deepEqual(requests.map(r=>r.kind),['product.update']);
  assert.equal(requests[0].payload.version,7);
  assert.equal(requests[0].payload.data.gtin,'012345678905');
  assert.equal(requests[0].payload.data.unit,'UN');
  assert.equal(requests[0].payload.data.name,'Aparelho novo');
  assert.equal('price' in requests[0].payload.data,false);
  dom.window.close();
});

test('saving a manual draft does not send stock or financial posting commands',async()=>{
  const {dom,document:d,requests}=await setup();
  d.querySelector('nav [data-page=orders]').click();
  const form=d.querySelector('#order-form');
  form.querySelector('[name=customer_name]').value='Cliente de demonstração';
  form.querySelector('[name=external_id]').value='MANUAL-UI-001';
  form.querySelector('[name=order_status]').value='draft';
  form.querySelector('[name=freight]').value='3';
  form.dispatchEvent(new dom.window.Event('submit',{bubbles:true,cancelable:true}));
  await new Promise(r=>setImmediate(r));
  assert.deepEqual(requests.map(r=>r.kind),['order.save']);
  assert.equal(requests[0].payload.status,'draft');
  assert.equal(requests[0].payload.freight,'3');
  assert.equal(requests[0].payload.channel,'local');
  assert.equal(requests[0].payload.store,'manual');
  dom.window.close();
});

test('cloning opens a draft and preserves original quantities and prices before saving',async()=>{
  const o=ownOrder('ORIGINAL','A');o.data.customer_name='Cliente de teste';o.data.items[0].quantity='2';o.data.items[0].unit_price='7.1234';
  const {dom,document:d,requests}=await setup({orders:[o]});
  dom.window.HTMLElement.prototype.scrollIntoView=()=>{};
  d.querySelector('nav [data-page=orders]').click();
  d.querySelector('[data-copy-sale]').click();
  const form=d.querySelector('#order-form');
  assert.equal(form.querySelector('[name=quantity]').value,'2');
  assert.equal(form.querySelector('[name=unit_price]').value,'7.1234');
  assert.equal(form.querySelector('[name=order_status]').value,'draft');
  assert.notEqual(form.querySelector('[name=external_id]').value,'ORIGINAL');
  assert.equal(requests.length,0);
  dom.window.close();
});

test('batch situation uses Bling situations, one change per selected order',async()=>{
  const {dom,document:d,requests}=await setup({orders:[ownOrder('P1','A')],situations:{names:{'6':'Em aberto','21':'Em digitação'},orders:{}}});
  d.querySelector('nav [data-page=orders]').click();
  d.querySelector('#sales-all').checked=true;
  d.querySelector('#sales-all').dispatchEvent(new dom.window.Event('change',{bubbles:true}));
  d.querySelector('#batch-bling-situation').value='21';
  d.querySelector('#batch-situation-apply').click();
  await new Promise(r=>setTimeout(r,10));
  assert.equal(requests[0].kind,'order.compat_situation');
  assert.equal(requests[0].payload.situation_id,21);
  dom.window.close();
});

test('payment register sends terms and rates without financial posting',async()=>{
  const {dom,document:d,requests}=await setup();
  dom.window.HTMLElement.prototype.scrollIntoView=()=>{};
  d.querySelector('[data-menu-target=payment_methods]').click();
  d.querySelector('[data-open-form=payment-method-form]').click();
  const form=d.querySelector('#payment-method-form');
  form.querySelector('[name=name]').value='Cartão local';
  form.querySelector('[name=days]').value='0/30/60';
  form.querySelector('[name=fee_percent]').value='2.5';
  form.querySelector('[name=business_days]').checked=true;
  form.dispatchEvent(new dom.window.Event('submit',{bubbles:true,cancelable:true}));
  await new Promise(r=>setImmediate(r));
  assert.deepEqual(requests.map(r=>r.kind),['payment_method.save']);
  assert.deepEqual(requests[0].payload.data.days,[0,30,60]);
  assert.equal(requests[0].payload.data.business_days,true);
  assert.equal(requests[0].payload.data.fee_percent,'2.5');
});

test('posted order displays the registered business situation and frozen payment plan',async()=>{
  const o=ownOrder('P1','A','shipped');o.data.situation='shipped';o.data.installments=[{due_date:'2026-12-05',amount:'10.00'}];o.data.payment_forecasts=[{fee:'0.50',expected_on:'2026-12-07'}];
  const {dom,document:d,requests}=await setup({orders:[o]});
  dom.window.HTMLElement.prototype.scrollIntoView=()=>{};
  d.querySelector('nav [data-page=orders]').click();d.querySelector('[data-edit-sale]').click();
  assert.equal(d.querySelector('#order-form [name=order_status]').value,'shipped');
  assert.match(d.querySelector('#order-form').textContent,/05\/12\/2026/);
  assert.match(d.querySelector('#order-form').textContent,/07\/12\/2026/);
  assert.equal(d.querySelector('#order-form fieldset').disabled,true);
  assert.equal(requests.length,0);
});

test('sales total updates from quantities prices freight and discount before saving',async()=>{
  const {dom,document:d,requests}=await setup();
  dom.window.HTMLElement.prototype.scrollIntoView=()=>{};
  d.querySelector('nav [data-page=orders]').click();d.querySelector('[data-open-form=order-form]').click();
  const f=d.querySelector('#order-form');
  f.querySelector('[name=quantity]').value='3';f.querySelector('[name=unit_price]').value='7.1234';
  f.querySelector('[name=freight]').value='5';f.querySelector('[name=discount]').value='3';
  f.querySelector('[name=quantity]').dispatchEvent(new dom.window.Event('input',{bubbles:true}));
  assert.match(d.querySelector('#sale-total').textContent,/23,37/);
  assert.equal(requests.length,0);
});

test('physical production saves the finished item separately from its component rows',async()=>{
  const product={sku:'finished',name:'Conjunto físico',kind:'simple',components:[],balances:[]};
  const {dom,document:d,requests}=await setup({products:[product,{...product,sku:'part',name:'Insumo'}]});
  dom.window.HTMLElement.prototype.scrollIntoView=()=>{};
  d.querySelector('[data-menu-target=production]').click();d.querySelector('[data-open-form=production-form]').click();
  const f=d.querySelector('#production-form');
  f.querySelector('select[name=sku]').value='finished';f.querySelector('input[name=quantity]').value='3';
  f.querySelector('.item-line [name=sku]').value='part';f.querySelector('.item-line [name=quantity]').value='2';
  f.dispatchEvent(new dom.window.Event('submit',{bubbles:true,cancelable:true}));await new Promise(r=>setImmediate(r));
  assert.deepEqual(requests.map(r=>r.kind),['production.save']);
  assert.equal(requests[0].payload.sku,'finished');assert.equal(requests[0].payload.quantity,'3');
  assert.deepEqual(requests[0].payload.components,[{sku:'part',quantity:'2'}]);
});

test('physical delivery keeps a receipt identity and does not emit fiscal or financial commands',async()=>{
  const o={id:'OP1',status:'running',data:{reference:'OP-1',sku:'finished',quantity:'3',completed:'1',reserved_quantity:'2',version:2,origin:'geral',destination:'geral',components:[{sku:'demo.aparelho',quantity:'1'}]}};
  const {dom,document:d,requests}=await setup({production:{orders:[o],receipts:[]}});
  d.querySelector('[data-menu-target=production]').click();d.querySelector('[data-open-production]').click();
  const f=d.querySelector('#production-deliver');const receipt=f.querySelector('[name=receipt_id]').value;
  f.dispatchEvent(new dom.window.Event('submit',{bubbles:true,cancelable:true}));await new Promise(r=>setImmediate(r));
  assert.deepEqual(requests.map(r=>r.kind),['production.deliver']);
  assert.equal(requests[0].payload.id,'OP1');assert.equal(requests[0].payload.quantity,'2');
  assert.equal(requests[0].payload.receipt_id,receipt);
});

test('financial list displays the frozen payment method name from a sales order',async()=>{
  const o=ownOrder('P1','A');o.data.payment_method={id:'method',version:1,name:'Boleto local 0/30/60'};
  const {document:d}=await setup({orders:[o],accounts:[{id:'A1',document_id:o.id,kind:'receivable',status:'open'}],finance:{installments:[{id:'I1',account_id:'A1',kind:'receivable',account_status:'open',due_date:'2026-11-05',amount:'10.00',remaining:'10.00',paid:'0'}],banks:[],payments:[],matches:[]}});
  d.querySelector('nav [data-page=accounts]').click();d.querySelector('[data-finance-kind=receivable]').click();
  assert.match(d.querySelector('.finance-ledger').textContent,/Boleto local 0\/30\/60/);
  assert.doesNotMatch(d.querySelector('.finance-ledger').textContent,/\[object Object\]/);
});

test('explicit price preview updates unsaved item prices and carries its token when saved',async()=>{
  const l={id:'L1',name:'Dez por cento',status:'active',data:{mode:'percent',scope:'all',action:'discount',value:'10',prices:{}}};
  const {dom,document:d,requests}=await setup({price_lists:[l],price_preview:{token:'frozen-quote-token',prices:{'demo.aparelho':'90.0000'}}});
  dom.window.HTMLElement.prototype.scrollIntoView=()=>{};
  d.querySelector('nav [data-page=orders]').click();d.querySelector('[data-open-form=order-form]').click();
  const f=d.querySelector('#order-form');f.querySelector('[name=customer_name]').value='Cliente local';f.querySelector('[name=price_list_id]').value='L1';
  f.querySelector('#sale-apply-prices').click();await new Promise(r=>setImmediate(r));
  assert.equal(requests.length,1);assert.equal(requests[0].price_list_id,'L1');assert.equal(requests[0].kind,undefined);
  assert.equal(f.querySelector('[name=unit_price]').value,'90.0000');assert.equal(f.querySelector('[name=price_quote_token]').value,'frozen-quote-token');
  f.dispatchEvent(new dom.window.Event('submit',{bubbles:true,cancelable:true}));await new Promise(r=>setImmediate(r));
  assert.equal(requests[1].kind,'order.save');assert.equal(requests[1].payload.price_quote_token,'frozen-quote-token');
  assert.equal(requests[1].payload.items[0].unit_price,'90.0000');
});

test('seller identity and commission policy save together without creating access credentials',async()=>{
  const {dom,document:d,requests}=await setup();dom.window.HTMLElement.prototype.scrollIntoView=()=>{};
  d.querySelector('[data-menu-target=sellers]').click();d.querySelector('[data-open-form=seller-form]').click();
  const f=d.querySelector('#seller-form');f.querySelector('[name=name]').value='Vendedor fictício';f.querySelector('[name=seller_rate]').value='7.5';f.querySelector('[name=seller_release]').value='first';
  assert.equal(f.querySelector('[type=password]'),null);
  f.dispatchEvent(new dom.window.Event('submit',{bubbles:true,cancelable:true}));await new Promise(r=>setImmediate(r));
  assert.deepEqual(requests.map(r=>r.kind),['seller.save']);assert.equal(requests[0].payload.data.release,'first');
  assert.equal(requests[0].payload.data.rate,'7.5');assert.equal(requests[0].payload.contact.data.name,'Vendedor fictício');assert.ok(requests[0].payload.contact.data.roles.includes('seller'));
  assert.equal(requests[0].payload.contact.data.seller_rate,undefined);
});

test('product totals exclude quarantine without hiding its physical balance from stock history',async()=>{
  const p={sku:'part',name:'Produto local',kind:'simple',components:[],price:'10',cost_price:'2',balances:[{depot:'geral',physical:'8',reserved:'0',available:'8',in_total:true},{depot:'quarantine',physical:'5',reserved:'0',available:'5',in_total:false}]};
  const {document:d}=await setup({products:[p]});d.querySelector('nav [data-page=products]').click();
  // M-114/M-115/M-200: seleção | Descrição | Condição | Cor | Código | Modelo | Custo | Estoque (as colunas que o
  // Layout mostra de início; Modelo entrou no padrão em 30/11/2026, com o modelo da mala). M-212: + Produto
  // modelo antes da Cor; a Modelo virou "Modelo do certificado".
  const cells=d.querySelector('.product-list tbody tr').querySelectorAll('td');assert.equal(cells.length,9);assert.equal(cells[8].textContent,'8');
});

test('quarantine is not offered for new sales while the depot form keeps its physical purpose explicit',async()=>{
  const {dom,document:d,requests}=await setup({deposits:[{id:'geral',name:'Geral',is_default:true},{id:'avaria',name:'Avarias',purpose:'quarantine'}]});dom.window.HTMLElement.prototype.scrollIntoView=()=>{};
  d.querySelector('nav [data-page=orders]').click();d.querySelector('[data-open-form=order-form]').click();
  assert.doesNotMatch(d.querySelector('#order-form [name=depot]').textContent,/Avarias/);
  d.querySelector('[data-menu-target=deposits]').click();d.querySelector('[data-open-form=depot-settings-form]').click();
  const f=d.querySelector('#depot-settings-form');f.querySelector('[name=name]').value='Quarentena local';f.querySelector('[name=purpose]').value='quarantine';f.querySelector('[name=purpose]').dispatchEvent(new dom.window.Event('change',{bubbles:true}));
  f.dispatchEvent(new dom.window.Event('submit',{bubbles:true,cancelable:true}));await new Promise(r=>setImmediate(r));
  assert.deepEqual(requests.map(r=>r.kind),['depot.save']);assert.equal(requests[0].payload.exclude_from_total,true);assert.equal(requests[0].payload.purpose,'quarantine');
});

test('return receipt supports mixed inspection for the same SKU and excludes unread zero lines',async()=>{
  const c={id:'CASE1',order_id:'ORDER1',cycle:1,status:'open',created_at:'2026-11-05T12:00:00Z',sale_number:'DEV-1',remaining:{'demo.aparelho':'2','demo.fone':'1'},refund_available:'0',data:{reason:'Teste'}};
  const {dom,document:d,requests}=await setup({deposits:[{id:'geral',name:'Geral',is_default:true},{id:'quarantine',name:'Avarias',purpose:'quarantine',status:'active'}],returns:{cases:[c],receipts:[],refunds:[]}});
  d.querySelector('[data-menu-target=returns]').click();
  d.querySelector('[data-split-return]').click();const rows=d.querySelectorAll('.return-read-row');
  rows[0].querySelector('[name=quantity]').value='1';rows[1].querySelector('[name=quantity]').value='1';
  rows[1].querySelector('[name=condition]').value='damaged';rows[1].querySelector('[name=condition]').dispatchEvent(new dom.window.Event('change',{bubbles:true}));
  const f=d.querySelector('#return-receive');f.querySelector('[name=receipt_id]').value='REC-001';f.dispatchEvent(new dom.window.Event('submit',{bubbles:true,cancelable:true}));await new Promise(r=>setImmediate(r));
  assert.deepEqual(requests.map(r=>r.kind),['returns.receive']);
  assert.deepEqual(requests[0].payload.lines,[{sku:'demo.aparelho',quantity:'1',condition:'new',destination:'geral'},{sku:'demo.aparelho',quantity:'1',condition:'damaged',destination:'quarantine'}]);
});

test('refund approval targets the sale and only creates the separate obligation',async()=>{
  const c={id:'CASE1',order_id:'ORDER1',cycle:1,status:'open',created_at:'2026-11-05T12:00:00Z',sale_number:'DEV-1',remaining:{'demo.aparelho':'1'},refund_available:'50',data:{reason:'Teste'}};
  const r={id:'R1',case_id:c.id,order_id:c.order_id,status:'received',created_at:c.created_at,data:{reference:'REC-1',lines:[{sku:'demo.aparelho',quantity:'1',condition:'new',destination:'geral'}]}};
  const {dom,document:d,requests}=await setup({returns:{cases:[c],receipts:[r],refunds:[]}});
  d.querySelector('[data-menu-target=returns]').click();const f=d.querySelector('#return-refund');
  f.querySelector('[name=amount]').value='20';f.querySelector('[name=reference]').value='REF-1';f.querySelector('[name=reason]').value='Aprovação local';
  f.dispatchEvent(new dom.window.Event('submit',{bubbles:true,cancelable:true}));await new Promise(r=>setImmediate(r));
  assert.deepEqual(requests.map(r=>r.kind),['returns.refund']);assert.equal(requests[0].payload.id,'ORDER1');assert.equal(requests[0].payload.amount,'20');
});

test('integration reads show identity limits and never turn an authorization check into publication',async()=>{
  const policy={channel:'amazon',store:'native-a',status:'shadow',data:{name:'Loja Amazon',platform:'amazon',credentials_present:true,last_test_at:null,token_expires_at:null,cancellation:'review',source_stock_enabled:false,source_profile:null,authorization_read:{state:'identity_review',current:true,http_status:200,checked_at:'2026-11-05T12:00:00Z',identity_match:null,publication_enabled:false}}};
  const {dom,document:d,requests}=await setup({integration_registry:{policies:[policy],unbound_profiles:[],observed_profiles:68}});
  dom.window.HTMLElement.prototype.scrollIntoView=()=>{};
  d.querySelector('nav [data-page=integrations]').click();
  assert.match(d.querySelector('main').textContent,/Leitura confirmada; conferir identidade/);
  d.querySelector('[data-policy-select]').click();
  assert.match(d.querySelector('main').textContent,/não confirmou de forma independente/);
  assert.match(d.querySelector('main').textContent,/nenhum envio às contas foi ativado/);
  assert.deepEqual(requests,[]);
});

const proposalFixture=()=>({id:'proposal-a',status:'open',history:[],data:{number:'PROP-1',version:3,revision:2,date:'2026-11-05',channel:'local',store:'manual',customer_name:'Cliente fictício',items:[{sku:'demo.aparelho',quantity:'2',unit_price:'12.3456'}],freight:'3.00',discount:'1.00',charges:'0.00',other_total:'0.00',total:'26.69'}});

test('commercial proposal opens a draft sale for review with no request until save',async()=>{
  const q=proposalFixture(),{dom,document:d,requests}=await setup({proposals:[q]});
  dom.window.HTMLElement.prototype.scrollIntoView=()=>{};
  d.querySelector('[data-menu-target=proposals]').click();
  d.querySelector('[data-proposal-sale]').click();
  const form=d.querySelector('#order-form');
  assert.equal(requests.length,0);
  assert.equal(form.querySelector('[name=proposal_id]').value,q.id);
  assert.equal(form.querySelector('[name=proposal_version]').value,'3');
  assert.equal(form.querySelector('[name=order_status]').value,'draft');
  assert.equal(form.querySelector('[name=unit_price]').value,'12.3456');
  assert.equal(form.querySelector('[name=price_list_id]').value,'');
  assert.match(form.textContent,/Abrir este formulário não registra pedido/);
  form.dispatchEvent(new dom.window.Event('submit',{bubbles:true,cancelable:true}));
  await new Promise(r=>setImmediate(r));
  assert.equal(requests.length,1);
  assert.equal(requests[0].kind,'order.save');
  assert.equal(requests[0].payload.proposal_id,q.id);
  assert.equal(requests[0].payload.proposal_version,3);
  assert.equal(requests[0].payload.status,'draft');
});

test('saving new proposal revision includes unsaved values and total follows item removal',async()=>{
  const q=proposalFixture(),{dom,document:d,requests}=await setup({proposals:[q]});
  dom.window.HTMLElement.prototype.scrollIntoView=()=>{};
  d.querySelector('[data-menu-target=proposals]').click();
  d.querySelector('[data-edit-proposal]').click();
  const form=d.querySelector('#proposal-form');
  form.querySelector('[name=introduction]').value='Condição revisada';
  form.querySelector('[name=other_total]').value='20.00';
  form.querySelector('[data-remove-item]').click();
  assert.equal(form.querySelectorAll('.item-line').length,0);
  assert.equal(d.querySelector('#proposal-total').textContent.replace(/\s/g,''),'R$22,00');
  form.querySelector('[data-proposal-command="proposal.revise"]').click();
  await new Promise(r=>setImmediate(r));
  assert.equal(requests.length,1);
  assert.equal(requests[0].kind,'proposal.revise');
  assert.equal(requests[0].payload.introduction,'Condição revisada');
  assert.equal(requests[0].payload.version,3);
  assert.deepEqual(requests[0].payload.items,[]);
  assert.equal(requests[0].payload.other_total,'20.00');for(const key of ['sku','quantity','unit_price'])assert.ok(!Object.hasOwn(requests[0].payload,key));
});

test('canceling proposal conversion does not carry its origin into a later manual sale',async()=>{
  const q=proposalFixture(),{dom,document:d,requests}=await setup({proposals:[q]});
  dom.window.HTMLElement.prototype.scrollIntoView=()=>{};
  d.querySelector('[data-menu-target=proposals]').click();
  d.querySelector('[data-proposal-sale]').click();
  d.querySelector('#sale-form-cancel').click();
  d.querySelector('[data-open-form="order-form"]').click();
  assert.equal(d.querySelector('#order-form [name=proposal_id]'),null);
  assert.deepEqual(requests,[]);
});


test('proposal save sends item fields only inside the items list',async()=>{
 const {dom,document:d,requests}=await setup();
 dom.window.HTMLElement.prototype.scrollIntoView=()=>{};
 d.querySelector('[data-menu-target=proposals]').click();
 d.querySelector('[data-open-form="proposal-form"]').click();
 const f=d.querySelector('#proposal-form');f.querySelector('[name=customer_name]').value='Cliente de teste';
 f.dispatchEvent(new dom.window.Event('submit',{bubbles:true,cancelable:true}));
 await new Promise(r=>setImmediate(r));
 assert.equal(requests[0].kind,'proposal.save');
 assert.equal(requests[0].payload.items[0].sku,'demo.aparelho');
 for(const key of ['sku','quantity','unit_price','account','id','version'])assert.ok(!Object.hasOwn(requests[0].payload,key));
});

const cashFixture=()=>({id:'cash-a',status:'open',data:{register:'Balcão fictício',store:'manual',channel:'local',opened_by:'Operador local',opened_at:'2026-11-05T12:00:00Z',opening:'100.00',version:7},summary:{groups:[{method_id:'cash',name:'Dinheiro',type:'cash',sales:'0.00',expected:'100.00'}],supplies:'0.00',withdrawals:'0.00',pending:[],sales:[],cash_expected:'100.00'},operations:[]});

test('cash opening declares physical float and never creates financial revenue',async()=>{
 const {dom,document:d,requests}=await setup();
 dom.window.HTMLElement.prototype.scrollIntoView=()=>{};
 d.querySelector('[data-menu-target=cash_register]').click();d.querySelector('[data-open-form="cash-open-form"]').click();
 const f=d.querySelector('#cash-open-form');f.querySelector('[name=register]').value='Balcão fictício';f.querySelector('[name=opening]').value='100.00';
 f.dispatchEvent(new dom.window.Event('submit',{bubbles:true,cancelable:true}));await new Promise(r=>setImmediate(r));
 assert.deepEqual(requests.map(r=>r.kind),['cash.open']);
 assert.deepEqual(requests[0].payload,{register:'Balcão fictício',channel:'local',store:'manual',opening:'100.00'});
});

test('cash closure starts with blank counts and sends the selected register version',async()=>{
 const c=cashFixture(),{dom,document:d,requests}=await setup({cash_register:[c]});
 d.querySelector('[data-menu-target=cash_register]').click();d.querySelector('[data-cash-select]').click();
 const f=d.querySelector('#cash-close-form'),count=f.querySelector('[data-cash-count]');
 assert.equal(count.value,'');count.value='99.50';f.querySelector('[name=reason]').value='Falta conferida';
 f.dispatchEvent(new dom.window.Event('submit',{bubbles:true,cancelable:true}));await new Promise(r=>setImmediate(r));
 assert.equal(requests[0].kind,'cash.close');assert.deepEqual(requests[0].payload,{id:'cash-a',version:7,counted:{cash:'99.50'},reason:'Falta conferida'});
});

test('physical cash operation does not send an implicit transfer or account settlement',async()=>{
 const {dom,document:d,requests}=await setup({cash_register:[cashFixture()]});
 d.querySelector('[data-menu-target=cash_register]').click();d.querySelector('[data-cash-select]').click();
 const f=d.querySelector('#cash-operation-form');f.querySelector('[name=operation]').value='withdraw';f.querySelector('[name=amount]').value='20.00';f.querySelector('[name=reference]').value='W1';f.querySelector('[name=reason]').value='Retirada física';
 f.dispatchEvent(new dom.window.Event('submit',{bubbles:true,cancelable:true}));await new Promise(r=>setImmediate(r));
 assert.deepEqual(requests.map(r=>r.kind),['cash.withdraw']);assert.equal(requests[0].payload.id,'cash-a');assert.ok(!Object.hasOwn(requests[0].payload,'bank_id'));
});

test('cash refund uses an existing payment and never sends a second financial payment',async()=>{
 const c=cashFixture();c.summary.refund_candidates=[{id:'refund-paid-1',number:'PDV-001',amount:'5.00',created_at:'2026-11-05T12:05:00Z'}];
 const method={id:'cash-method',name:'Dinheiro',status:'active',data:{type:'cash',applicability:'both',bank_id:'cash-bank'}};
 const {dom,document:d,requests}=await setup({cash_register:[c],payment_methods:[method]});
 d.querySelector('[data-menu-target=cash_register]').click();d.querySelector('[data-cash-select]').click();
 const f=d.querySelector('#cash-refund-form');f.querySelector('[name=reason]').value='Dinheiro já devolvido';
 f.dispatchEvent(new dom.window.Event('submit',{bubbles:true,cancelable:true}));
 await new Promise(r=>setImmediate(r));
 assert.deepEqual(requests.map(r=>r.kind),['cash.refund']);
 assert.deepEqual(requests[0].payload,{id:'cash-a',version:7,payment_id:'refund-paid-1',method_id:'cash-method',reason:'Dinheiro já devolvido'});
});

test('verified cash requires a reason before withdrawing its conference for correction',async()=>{
 const c=cashFixture();c.status='verified';c.data.verified_by='Responsável';c.data.verified_at='2026-11-05T13:00:00Z';c.data.verification_reason='Conferido';
 const {dom,document:d,requests}=await setup({cash_register:[c]});
 d.querySelector('[data-menu-target=cash_register]').click();d.querySelector('[data-cash-select]').click();
 const f=d.querySelector('#cash-status-form');assert.equal(f.querySelector('[name=reason]').required,true);
 f.querySelector('[name=reason]').value='Corrigir classificação';f.querySelector('[value=unverify]').click();
 await new Promise(r=>setImmediate(r));
 assert.deepEqual(requests.map(r=>r.kind),['cash.unverify']);assert.equal(requests[0].payload.reason,'Corrigir classificação');
});

test('price preview in a proposal updates its own items and total without saving an order',async()=>{
 const q=proposalFixture();q.data.items=[{sku:'demo.aparelho',quantity:'2',unit_price:'12.3456'}];
 const list={id:'price-a',name:'Lista local',status:'active',version:1,data:{mode:'percent'}};
 const {dom,document:d,requests}=await setup({proposals:[q],price_lists:[list],price_preview:{prices:{'demo.aparelho':'9.0000'},token:'preview-only'}});
 dom.window.HTMLElement.prototype.scrollIntoView=()=>{};
 d.querySelector('[data-menu-target=proposals]').click();d.querySelector('[data-edit-proposal]').click();
 const f=d.querySelector('#proposal-form');f.querySelector('[name=price_list_id]').value='price-a';f.querySelector('#sale-apply-prices').click();await new Promise(r=>setImmediate(r));
 assert.equal(f.querySelector('[name=unit_price]').value,'9.0000');
 assert.equal(d.querySelector('#proposal-total').textContent.replace(/\s/g,''),'R$20,00');
 assert.equal(requests.length,1);assert.equal(requests[0].price_list_id,'price-a');assert.ok(!requests[0].kind);
});

test('POS product search adds canonical items without submitting a sale or losing GTIN zeros',async()=>{
 const product={sku:'demo.aparelho',name:'Aparelho de teste',kind:'simple',components:[],price:'12.3456',details:{gtin:'0123456789012'},balances:[{depot:'geral',physical:'8',reserved:'0',available:'8'}]};
 const {dom,document:d,requests}=await setup({cash_register:[cashFixture()],products:[product]});
 d.querySelector('[data-menu-target=pos]').click();
 const search=d.querySelector('#pos-product-search');search.value='0123456789012';
 search.dispatchEvent(new dom.window.KeyboardEvent('keydown',{key:'Enter',bubbles:true,cancelable:true}));
 assert.equal(d.querySelectorAll('#pos-order-form .item-line').length,1);
 assert.equal(d.querySelector('#pos-order-form [name=sku]').value,'demo.aparelho');
 assert.equal(d.querySelector('#pos-order-form [name=unit_price]').value,'12.3456');
 assert.deepEqual(requests,[]);
 const f=d.querySelector('#pos-order-form');f.dispatchEvent(new dom.window.Event('submit',{bubbles:true,cancelable:true}));await new Promise(r=>setImmediate(r));
 assert.equal(requests[0].kind,'pos.save');assert.equal(requests[0].payload.cash_id,'cash-a');assert.equal(requests[0].payload.cash_version,7);
 assert.equal(requests[0].payload.order.items[0].sku,'demo.aparelho');
 assert.ok(!Object.hasOwn(requests[0].payload.order,'status'));
});

test('POS duplicate GTIN blocks insertion and does not auto-save a guessed product',async()=>{
 const products=['a','b'].map(sku=>({sku,name:sku,kind:'simple',components:[],price:'1',details:{gtin:'0123456789012'},balances:[]}));
 const {dom,document:d,requests}=await setup({cash_register:[cashFixture()],products});
 d.querySelector('[data-menu-target=pos]').click();const s=d.querySelector('#pos-product-search');s.value='0123456789012';
 s.dispatchEvent(new dom.window.KeyboardEvent('keydown',{key:'Enter',bubbles:true,cancelable:true}));
 assert.equal(d.querySelectorAll('#pos-order-form .item-line').length,0);assert.deepEqual(requests,[]);
 assert.match(d.querySelector('#notice').textContent,/mais de um produto/);
});

test('POS finalization sends only the reviewed saved order, tender and local cash receipt',async()=>{
 const order=ownOrder('POS-1','manual','draft');order.data={...order.data,channel:'local',external_id:'PDV-001',version:3,pos:{cash_id:'cash-a',stage:'draft'},date:'2026-11-05'};
 const method={id:'cash-method',name:'Dinheiro',status:'active',data:{type:'cash',applicability:'both'}};
 const {dom,document:d,requests}=await setup({orders:[order],cash_register:[cashFixture()],payment_methods:[method],finance:{banks:[{id:'cash-bank',name:'Caixa local',balance:'1000'}],installments:[],payments:[],matches:[]}});
 d.querySelector('[data-menu-target=pos]').click();d.querySelector('[data-pos-edit]').click();d.querySelector('[data-pos-tab=payment]').click();
 const f=d.querySelector('#pos-checkout-form');f.querySelector('[name=receipt]').value='received';f.querySelector('[name=bank_id]').value='cash-bank';
 const received=f.querySelector('[name=cash_received]');received.value='30.00';received.dispatchEvent(new dom.window.Event('input',{bubbles:true}));
 assert.equal(d.querySelector('#pos-change').textContent.replace(/\s/g,''),'R$20,00');assert.deepEqual(requests,[]);
 f.dispatchEvent(new dom.window.Event('submit',{bubbles:true,cancelable:true}));await new Promise(r=>setImmediate(r));
 assert.equal(requests.length,1);assert.equal(requests[0].kind,'pos.finalize');
 assert.equal(requests[0].payload.id,'POS-1');assert.equal(requests[0].payload.version,3);assert.equal(requests[0].payload.cash_version,7);
 assert.equal(requests[0].payload.tenders[0].receipt,'received');assert.equal(requests[0].payload.cash_received,'30.00');
 assert.ok(!requests.some(r=>r.kind.startsWith('fiscal')||r.kind.startsWith('channel')));
});

test('product tabs preserve unsaved metadata and submit changed recipe with its own version',async()=>{
 const kit={sku:'kit.local',name:'Kit local',kind:'kit',price:'10',cost_price:'0',balances:[],components:[{sku:'part.local',quantity:'1.000'}],details:{version:3,status:'active'},structure:{version:4,mode:'virtual',components:[{sku:'part.local',quantity:'1.000'}],expanded:[{sku:'part.local',quantity:'1.000'}]}};
 const part={sku:'part.local',name:'Peça',kind:'simple',price:'1',cost_price:'0',balances:[],components:[],details:{version:0,status:'active'}};
 const {dom,document:d,requests}=await setup({products:[kit,part]});
 dom.window.HTMLElement.prototype.scrollIntoView=()=>{};d.querySelector('nav [data-page=products]').click();d.querySelector('[data-edit-product="kit.local"]').click();
 const f=d.querySelector('#product-edit-form');f.querySelector('[name=name]').value='Nome ainda digitado';
 f.querySelector('[data-product-edit-tab=structure]').click();assert.equal(f.querySelector('[name=name]').value,'Nome ainda digitado');assert.equal(requests.length,0);
 const q=f.querySelector('[data-p2-estrutura-linha] [name=quantity]');q.value='2';q.dispatchEvent(new dom.window.Event('input',{bubbles:true}));
 fecharCadastro(d);await ticks();
 // M-111: o motivo (que o servidor exige) é pedido numa janela ao salvar; Cancelar não grava.
 const motivo=()=>d.getElementById('p2-estrutura-motivo');
 assert.ok(motivo());assert.equal(requests.length,0);
 motivo().querySelector('[data-p2-motivo="nao"]').click();await new Promise(r=>setImmediate(r));
 assert.equal(motivo(),null);assert.equal(requests.length,0);assert.equal(f.isConnected,true,'M-362: cancelou, fica');await ticks();
 fecharCadastro(d);await ticks();
 motivo().querySelector('[data-p2-motivo="sim"]').click();await new Promise(r=>setImmediate(r));
 assert.match(motivo().querySelector('[role=alert]').textContent,/Informe o motivo/);assert.equal(requests.length,0);
 motivo().querySelector('[name=p2_estrutura_motivo]').value='  Duas peças por kit ';motivo().querySelector('[data-p2-motivo="sim"]').click();
 for(let i=0;i<3;i++)await new Promise(r=>setImmediate(r));
 assert.deepEqual(requests.map(r=>r.kind),['product.update']);const p=requests[0].payload;
 assert.equal(p.sku,'kit.local');assert.equal(p.version,3);assert.equal(p.data.name,'Nome ainda digitado');
 assert.deepEqual(p.structure,{version:4,components:[{sku:'part.local',quantity:'2'}],reason:'Duas peças por kit'});
 assert.ok(!Object.hasOwn(p.data,'sku')&&!Object.hasOwn(p.data,'quantity')&&!Object.hasOwn(p.data,'structure_reason')&&!Object.hasOwn(p.data,'p2_estrutura_motivo'));
});

// M-111 (27/11/2026): a aba Estrutura só aparece no produto composto. A receita física guardada de um
// produto simples continua guardada: o Fechar não manda estrutura nenhuma.
test('a simple product with a physical recipe has no Estrutura tab and saving keeps the recipe untouched',async()=>{
 const part={sku:'part',name:'Peça',kind:'simple',price:'1',cost_price:'0',balances:[],components:[],details:{version:0,status:'active'}};
 const physical={...part,sku:'assembly',name:'Montado',structure:{version:2,mode:'physical',components:[{sku:'part',quantity:'1'}],expanded:[{sku:'part',quantity:'1'}]}};
 const {dom,document:d,requests}=await setup({products:[physical,part]});
 dom.window.HTMLElement.prototype.scrollIntoView=()=>{};d.querySelector('nav [data-page=products]').click();d.querySelector('[data-edit-product="assembly"]').click();
 const f=d.querySelector('#product-edit-form');
 assert.equal(f.querySelector('[data-product-edit-tab=structure]'),null);assert.equal(f.querySelector('[data-product-section=structure]'),null);
 fecharCadastro(d,{mexe:true});await ticks();
 assert.equal(requests[0].kind,'product.update');assert.equal('structure' in requests[0].payload,false);assert.equal(d.getElementById('p2-estrutura-motivo'),null);
});

test('production explicitly applies a versioned master recipe before saving its own plan',async()=>{
 const part={sku:'part',name:'Peça',kind:'simple',price:'1',cost_price:'0',balances:[],components:[],details:{version:0,status:'active'}};
 const physical={...part,sku:'assembly',name:'Montado',structure:{version:2,mode:'physical',components:[{sku:'part',quantity:'2.000'}],expanded:[{sku:'part',quantity:'2.000'}]}};
 const {dom,document:d,requests}=await setup({products:[physical,part]});
 d.querySelector('[data-menu-target=production]').click();const f=d.querySelector('#production-form');f.querySelector('#production-use-structure').click();
 assert.equal(requests.length,0);f.dispatchEvent(new dom.window.Event('submit',{bubbles:true,cancelable:true}));await new Promise(r=>setImmediate(r));
 assert.equal(requests[0].kind,'production.save');assert.equal(requests[0].payload.structure_version,2);assert.deepEqual(requests[0].payload.components,[{sku:'part',quantity:'2.000'}]);
});

test('editing production ingredients removes the master-recipe claim before save',async()=>{
 const part={sku:'part',name:'Peça',kind:'simple',price:'1',cost_price:'0',balances:[],components:[],details:{version:0,status:'active'}};
 const physical={...part,sku:'assembly',name:'Montado',structure:{version:2,mode:'physical',components:[{sku:'part',quantity:'2'}],expanded:[{sku:'part',quantity:'2'}]}};
 const {dom,document:d,requests}=await setup({products:[physical,part]});
 d.querySelector('[data-menu-target=production]').click();const f=d.querySelector('#production-form');f.querySelector('#production-use-structure').click();
 const q=f.querySelector('.item-line [name=quantity]');q.value='3';q.dispatchEvent(new dom.window.Event('change',{bubbles:true}));
 f.dispatchEvent(new dom.window.Event('submit',{bubbles:true,cancelable:true}));await new Promise(r=>setImmediate(r));
 assert.ok(!Object.hasOwn(requests[0].payload,'structure_version'));assert.deepEqual(requests[0].payload.components,[{sku:'part',quantity:'3'}]);
});

test('native Amazon observations are read-only and remain separate from active own orders',async()=>{
 const p={channel:'amazon',store:'account-a',status:'identity_review',data:{name:'Amazon local',platform:'amazon',credentials_present:true,cancellation:'review',source_stock_enabled:null}};
 const native={accounts:[{integration_id:'account-a',checked_at:'2026-11-05T20:00:00Z',state:'read_ok',http_status:200,has_more:true}],orders:[{channel:'amazon',store:'account-a',revision_conflict:false,data:{id:'701-1234567-1234567',updated_at:'2026-11-05T19:00:00Z',status:'UNSHIPPED',fulfilled_by:'MERCHANT',within_window:true,total:{amount:'20.25',currency:'BRL'},items:[{quantity:2,seller_sku:'kit<img src=x>'}]}}]};
 const {dom,document:d,requests}=await setup({integration_registry:{policies:[p],unbound_profiles:[],observed_profiles:68},native_orders:native});
 d.querySelector('nav [data-page=integrations]').click();d.querySelector('[data-policy-select]').click();
 assert.match(d.querySelector('main').textContent,/Pedidos lidos diretamente da conta/);assert.match(d.querySelector('main').textContent,/701-1234567-1234567/);
 assert.match(d.querySelector('main').textContent,/esta amostra não cobre o período inteiro/);assert.match(d.querySelector('main').textContent,/ainda não reservam peças/);
 assert.equal(d.querySelectorAll('main img').length,0);assert.equal(requests.length,0);
});

test('Shopee native view keeps a missing detail and zero-quantity item explicit without processing',async()=>{
 const p={channel:'shopee',store:'shop-a',status:'shadow',data:{name:'Shopee local',platform:'shopee',credentials_present:true,cancellation:'review',source_stock_enabled:true}};
 const native={accounts:[{integration_id:'shop-a',platform:'shopee',checked_at:'2026-11-05T20:00:00Z',state:'partial_read',http_status:200,has_more:true,missing_details:1}],orders:[{channel:'shopee',store:'shop-a',local_items:[{line_id:'123:0:0',state:'matched',sku:'demo.kit',kind:'kit'}],data:{id:'261105ABC123',updated_at:'2026-11-05T19:00:00Z',status:'CANCELLED',fulfilled_by:'SHOPEE',within_window:true,total:null,items:[{line_id:'123:0:0',quantity:0,seller_sku:null}]}}]};
 const {dom,document:d,requests}=await setup({integration_registry:{policies:[p],unbound_profiles:[],observed_profiles:68},native_orders:native});
 dom.window.HTMLElement.prototype.scrollIntoView=()=>{};d.querySelector('nav [data-page=integrations]').click();d.querySelector('[data-policy-select]').click();
 const text=d.querySelector('main').textContent;assert.match(text,/Shopee Open API v2/);assert.match(text,/Pedidos sem detalhe retornado: 1/);assert.match(text,/Quantidade zero na conta/);assert.match(text,/Vínculo exato: demo.kit/);assert.equal(requests.length,0);
});

test('native observations paginate locally and selecting another account resets the page without writes',async()=>{
 const policy=store=>({channel:'shopee',store,status:'shadow',data:{name:store,credentials_present:true,cancellation:'review'}});
 const account=integration_id=>({integration_id,platform:'shopee',state:'read_ok',has_more:false,pages_read:2,orders:Array(75).fill({})});
 const orders=Array.from({length:75},(_,i)=>({channel:'shopee',store:'A',local_items:[],data:{id:'ORDER-'+String(i).padStart(3,'0'),status:'COMPLETED',items:[],within_window:true}}));
 const {dom,document:d,requests}=await setup({integration_registry:{policies:[policy('A'),policy('B')],unbound_profiles:[],observed_profiles:2},native_orders:{accounts:[account('A'),account('B')],orders}});
 dom.window.HTMLElement.prototype.scrollIntoView=()=>{};
 d.querySelector('nav [data-page=integrations]').click();d.querySelector('[data-policy-select]').click();
 assert.match(d.querySelector('main').textContent,/2 páginas consultadas/);assert.match(d.querySelector('main').textContent,/ORDER-000/);
 assert.doesNotMatch(d.querySelector('main').textContent,/ORDER-074/);d.querySelector('[data-native-page="1"]').click();
 assert.match(d.querySelector('main').textContent,/ORDER-074/);assert.doesNotMatch(d.querySelector('main').textContent,/ORDER-000/);
 assert.equal(d.querySelector('[data-native-page="1"]').disabled,true);
 d.querySelectorAll('[data-policy-select]')[1].click();assert.equal(d.querySelector('[data-native-page="-1"]').disabled,true);assert.equal(requests.length,0);
});

test('purchase form generates exact draft installments without posting and submits metadata separately',async()=>{
 const {dom,document:d,requests}=await setup();dom.window.HTMLElement.prototype.scrollIntoView=()=>{};
 d.querySelector('nav [data-page=purchases]').click();d.querySelector('[data-open-form=purchase-form]').click();
 const f=d.querySelector('#purchase-form');f.querySelector('[name=supplier]').value='Fornecedor local';f.querySelector('[name=date]').value='2026-11-05';
 f.querySelector('[name=quantity]').value='2';f.querySelector('[name=unit_price]').value='10';f.querySelector('[name=freight]').value='0.01';
 f.querySelector('[name=terms_days]').value='0, 30';f.querySelector('#purchase-generate-plan').click();
 assert.equal(requests.length,0);assert.equal(f.querySelectorAll('[data-purchase-installment]').length,2);
 f.querySelector('[name=notes]').value='Instrução de entrega';f.dispatchEvent(new dom.window.Event('submit',{bubbles:true,cancelable:true}));await new Promise(r=>setImmediate(r));
 assert.equal(requests[0].kind,'purchase.create');assert.deepEqual(requests[0].payload.installments,[{due_date:'2026-11-05',amount:'10.01'},{due_date:'2026-12-05',amount:'10.00'}]);
 assert.equal(requests[0].payload.notes,'Instrução de entrega');assert.equal(requests[0].payload.refresh_contact,false);
});

test('purchase edit carries the version and payable method while omitting manual installment drafts',async()=>{
 const buy={id:'B1',status:'open',data:{version:2,number:'20',supplier:'Fornecedor congelado',date:'2026-11-05',depot:'geral',items:[{sku:'demo.aparelho',quantity:'2',unit_price:'10'}],total:'20',payment_method:{id:'M1',name:'Prazo original'},installments:[{due_date:'2026-12-05',amount:'20'}]}};
 const {dom,document:d,requests}=await setup({purchases:[buy],payment_methods:[]});dom.window.HTMLElement.prototype.scrollIntoView=()=>{};
 d.querySelector('nav [data-page=purchases]').click();d.querySelector('[data-edit-purchase]').click();const f=d.querySelector('#purchase-form');
 f.querySelector('[name=reason]').value='Previsão confirmada';f.querySelector('[name=expected_date]').value='2026-11-10';
 f.dispatchEvent(new dom.window.Event('submit',{bubbles:true,cancelable:true}));await new Promise(r=>setImmediate(r));
 assert.equal(requests[0].kind,'purchase.update');assert.equal(requests[0].payload.version,2);assert.equal(requests[0].payload.payment_method_id,'M1');
 assert.ok(!Object.hasOwn(requests[0].payload,'installments'));assert.equal(requests[0].payload.refresh_payment_method,false);
});

test('purchase filtering and selection do not generate stock or accounts and posted purchases remain locked',async()=>{
 const buy=(id,status,date)=>({id,status,data:{number:id,supplier:'Fornecedor',date,depot:'geral',items:[{sku:'demo.aparelho',quantity:'1',unit_price:'10'}],total:'10',accounts_posted:status==='partial'}});
 const {dom,document:d,requests}=await setup({purchases:[buy('B1','open','2026-11-05'),buy('B2','partial','2026-10-01')]});dom.window.HTMLElement.prototype.scrollIntoView=()=>{};
 d.querySelector('nav [data-page=purchases]').click();let f=d.querySelector('#purchase-filters');f.querySelector('[name=from]').value='2026-11-01';f.dispatchEvent(new dom.window.Event('submit',{bubbles:true,cancelable:true}));
 assert.equal(d.querySelectorAll('[data-purchase-select]').length,1);const check=d.querySelector('[data-purchase-select]');check.checked=true;check.dispatchEvent(new dom.window.Event('change',{bubbles:true}));assert.equal(d.querySelector('#purchase-print').disabled,false);
 f=d.querySelector('#purchase-filters');f.querySelector('[name=from]').value='';f.dispatchEvent(new dom.window.Event('submit',{bubbles:true,cancelable:true}));d.querySelector('[data-edit-purchase="B2"]').click();
 assert.equal(d.querySelector('#purchase-form fieldset').disabled,true);assert.equal(requests.length,0);
});

test('purchase bulk actions use only the selected purchases and partial receipt opens the exact purchase',async()=>{
 const buy=id=>({id,status:'open',data:{number:id,supplier:'Fornecedor',date:'2026-11-05',depot:'geral',items:[{sku:'demo.aparelho',quantity:'1',unit_price:'10'}],total:'10'}});
 const {dom,document:d,requests}=await setup({purchases:[buy('B1'),buy('B2')]});dom.window.HTMLElement.prototype.scrollIntoView=()=>{};
 d.querySelector('nav [data-page=purchases]').click();d.querySelector('[data-purchase-filter-toggle]').click();assert.equal(d.querySelector('#purchase-filter-options').open,true);
 const check=d.querySelector('[data-purchase-select="B2"]');check.checked=true;check.dispatchEvent(new dom.window.Event('change',{bubbles:true}));
 d.querySelector('[data-purchase-batch=accounts]').click();await new Promise(r=>setImmediate(r));
 assert.deepEqual(requests[0],{operation_key:requests[0].operation_key,kind:'purchases.batch',payload:{ids:['B2'],action:'accounts'}});
 d.querySelector('[data-receive-purchase="B1"]').click();assert.equal(d.querySelector('#receipt-purchase').value,'B1');assert.equal(d.querySelector('#receipt-form').closest('.panel').classList.contains('form-open'),true);
 assert.equal(requests.length,1);
});

test('TikTok native observations show missing quantities and special composition without operational commands',async()=>{
 const policy={channel:'tiktok',store:'TT1',status:'shadow',data:{name:'TikTok local',credentials_present:true,cancellation:'review'}};
 const native={accounts:[{integration_id:'TT1',platform:'tiktok',state:'partial_read',has_more:false,pages_read:1,coverage_review:true,identity_match:true}],orders:[{channel:'tiktok',store:'TT1',source_reconciliation:{state:'sku_difference',source_numbers:['300'],source_skus:['demo.outro'],unit_line_count_matches:null},local_items:[{line_id:'11',state:'matched',sku:'demo.kit',kind:'kit'}],data:{id:'7000000000000000001',status:'AWAITING_SHIPMENT',fulfilled_by:'TIKTOK',within_window:true,items:[{line_id:'11',quantity:null,quantity_review:true,composition_review:true,seller_sku:'demo.kit',sale_price:{amount:'15.005',currency:'BRL'}}]}}]};
 const {dom,document:d,requests}=await setup({integration_registry:{policies:[policy],unbound_profiles:[],observed_profiles:1},native_orders:native});dom.window.HTMLElement.prototype.scrollIntoView=()=>{};
 d.querySelector('nav [data-page=integrations]').click();d.querySelector('[data-policy-select]').click();const text=d.querySelector('main').textContent;
 assert.match(text,/TikTok Shop Orders 202309/);assert.match(text,/SKU do pedido na origem difere/);assert.match(text,/demo.outro/);assert.match(text,/Quantidade não informada/);assert.match(text,/Composição especial do canal/);assert.match(text,/contagem do canal exige conferência/);assert.doesNotMatch(text,/null ×/);assert.equal(requests.length,0);
});

test('Carrefour view labels a prior identity cache and keeps tax-mode review distinct from a new verification',async()=>{
 const policy={channel:'carrefour',store:'C1',status:'identity_review',data:{name:'Carrefour local',credentials_present:true,cancellation:'review'}};
 const native={accounts:[{integration_id:'C1',platform:'carrefour',state:'read_ok',has_more:false,pages_read:1,identity_match:true,identity_basis:'server_daily_cache',identity_checked_at:'2026-11-05T12:00:00Z'}],orders:[{channel:'carrefour',store:'C1',local_items:[],data:{id:'ORDER-1-A',status:'SHIPPING',within_window:true,tax_mode:'TAX_EXCLUDED',items:[{line_id:'L1',quantity:2,seller_sku:'demo.kit',unit_price:{amount:'10.125',currency:'BRL'}}]}}]};
 const {dom,document:d,requests}=await setup({integration_registry:{policies:[policy],unbound_profiles:[],observed_profiles:1},native_orders:native});dom.window.HTMLElement.prototype.scrollIntoView=()=>{};
 d.querySelector('nav [data-page=integrations]').click();d.querySelector('[data-policy-select]').click();const text=d.querySelector('main').textContent;
 assert.match(text,/Carrefour · Mirakl OR11/);assert.match(text,/Identidade baseada na verificação anterior/);assert.doesNotMatch(text,/Identidade da conta confirmada nesta consulta/);assert.match(text,/Modo fiscal dos valores retornados a conferir/);assert.match(text,/Preço unitário retornado/);assert.equal(requests.length,0);
});

test('Magalu native view labels its unfiltered sample without inventing a period or fulfillment',async()=>{
 const policy={channel:'magalu',store:'M1',status:'identity_review',data:{name:'Magalu local',credentials_present:true,cancellation:'review'}};
 const native={accounts:[{integration_id:'M1',platform:'magalu',state:'read_ok',has_more:true,pages_read:4,coverage_scope:'bounded_unfiltered',identity_match:null,date_from:null,date_to:null}],orders:[{channel:'magalu',store:'M1',local_items:[],data:{id:'123',status:'approved',within_window:null,fulfilled_by:null,items:[{line_id:'L1',quantity:2,seller_sku:'demo-kit',unit_price:{amount:'10.005',currency:'BRL'}}]}}]};
 const {dom,document:d,requests}=await setup({integration_registry:{policies:[policy],unbound_profiles:[],observed_profiles:1},native_orders:native});dom.window.HTMLElement.prototype.scrollIntoView=()=>{};
 d.querySelector('[data-page="integrations"]').click();d.querySelector('[data-policy-select]').click();const text=d.querySelector('main').textContent;
 assert.match(text,/Magalu Orders v1/);assert.match(text,/amostra sem filtro de data/);assert.match(text,/Sem janela de datas comprovada/);assert.doesNotMatch(text,/Atualização fora da janela/);assert.doesNotMatch(text,/Período consultado:/);assert.match(text,/10,01/);assert.equal(requests.length,0);
});

test('Mercado Livre view preserves cart identity without treating one order as the whole source cart',async()=>{
 const policy={channel:'ml',store:'ML1',status:'shadow',data:{name:'ML local',credentials_present:true,cancellation:'review'}};
 const native={accounts:[{integration_id:'ML1',platform:'ml',state:'read_ok',has_more:false,pages_read:1,identity_match:true,outside_window_count:5}],orders:[{channel:'ml',store:'ML1',source_reconciliation:{state:'group_identity_review',source_numbers:['300'],source_skus:[],unit_line_count_matches:null},local_items:[],data:{id:'2000011234567890',pack_id:'2000001234567890',status:'paid',within_window:true,fulfilled_by:null,items:[{line_id:'0',quantity:2,seller_sku:'demo.kit'}]}}]};
 const {dom,document:d,requests}=await setup({integration_registry:{policies:[policy],unbound_profiles:[],observed_profiles:1},native_orders:native});dom.window.HTMLElement.prototype.scrollIntoView=()=>{};
 d.querySelector('[data-page="integrations"]').click();d.querySelector('[data-policy-select]').click();const text=d.querySelector('main').textContent;
 assert.match(text,/Mercado Livre Orders/);assert.match(text,/5 pedidos com atualização fora da janela/);assert.match(text,/Carrinho: 2000001234567890/);assert.match(text,/Carrinho identificado na origem: conferir conjunto/);assert.equal(requests.length,0);
});

test('stock allocation opens read-only, keeps quantities commercial and submits exact order version and lot choices',async()=>{
 const order=ownOrder('LOT-UI','manual');order.data.version=7;
 const {dom,document:d,requests}=await setup({orders:[order]});dom.window.HTMLElement.prototype.scrollIntoView=()=>{};
 const previous=dom.window.fetch;
 dom.window.fetch=async(url,options)=>url.endsWith('/stock-allocation')?{ok:true,json:async()=>({id:'LOT-UI',version:7,depot:'geral',history:[],items:[{index:0,commercial_sku:'demo.aparelho.ci',quantity:'2',selected_sku:'demo.aparelho.ci',options:[{sku:'demo.aparelho.ci',capacity_including_this_order:'2',review:null},{sku:'demo.aparelho.sp',capacity_including_this_order:'3',review:null}]}]})}:previous(url,options);
 d.querySelector('nav [data-page=orders]').click();d.querySelector('[data-stock-allocation]').click();await new Promise(r=>setImmediate(r));
 assert.equal(requests.length,0);const form=d.querySelector('#stock-allocation-form');assert.ok(form);assert.equal(form.querySelector('[name=quantity]'),null);Object.defineProperty(form,'id',{value:form.querySelector('[name=id]')});
 form.querySelector('[data-allocation-index]').value='demo.aparelho.sp';form.querySelector('[name=reason]').value='Escolha local conferida';
 form.dispatchEvent(new dom.window.Event('submit',{bubbles:true,cancelable:true}));await new Promise(r=>setImmediate(r));
 assert.equal(requests.length,1);assert.equal(requests[0].kind,'order.allocate_stock');assert.equal(requests[0].payload.version,7);
 assert.deepEqual(requests[0].payload.items,[{index:0,sku:'demo.aparelho.sp'}]);assert.equal(requests[0].payload.id,'LOT-UI');
 assert.equal(d.querySelector('#stock-allocation-form'),null);
});




test('opening product details replaces the list; Fechar saves the change (M-362), restores the current search and says "Alterações salvas."; without a change it only closes',async()=>{
 const {dom,document:d,requests}=await setup();dom.window.HTMLElement.prototype.scrollIntoView=()=>{};
 d.querySelector('nav [data-page=products]').click();d.querySelector('#catalog-search [name=query]').value='aparelho';d.querySelector('#catalog-search').dispatchEvent(new dom.window.Event('submit',{bubbles:true,cancelable:true}));
 d.querySelector('[data-edit-product]').click();assert.ok(d.querySelector('#product-edit-form'));assert.equal(d.querySelector('.product-list'),null);assert.equal(d.querySelector('#product-form'),null);assert.equal(d.querySelector('#action-rail [data-open-form]'),null);
 fecharCadastro(d);assert.ok(d.querySelector('.product-list'));assert.equal(requests.length,0);assert.equal(avisoM362(d),'');
 d.querySelector('[data-edit-product]').click();d.querySelector('[name=name]').value='Nome novo';fecharCadastro(d);await ticks();
 assert.ok(d.querySelector('.product-list'));assert.equal(d.querySelector('#catalog-search [name=query]').value,'aparelho');
 assert.deepEqual(requests.map(r=>[r.kind,r.payload.data.name]),[['product.update','Nome novo']]);assert.equal(avisoM362(d),'Alterações salvas.');assert.equal(d.getElementById('notice').hidden,true);
});

// M-110 (27/11/2026): saíram da aba Características as dobras Código DUN, Listas de preço, Descrição
// complementar, Link Externo, Vídeo, Observações e Tags, o botão Histórico do cadastro e a frase do
// rodapé. Nada disso é apagado: o "Salvar produto" não manda essas chaves (o servidor mantém).
test('M-110: Características keeps only MARKETING; DUN, price lists, complementary text, links, notes and tags never go, the hidden measures stay as loaded',async()=>{
 const product={sku:'demo.aparelho',name:'Aparelho',kind:'simple',components:[],balances:[],details:{version:2,status:'active',condition:'unspecified',production:'',free_shipping:null,dimension_unit:'m',width_cm:'30.000',height_cm:null,length_cm:null,weight_kg:'1.500',dun:[{code:'17891234567892',quantity:'12'}],tags:['Azul'],notes:'Nota',external_link:'https://exemplo.com/p',video_url:'https://exemplo.com/v',short_description_html:'<p>Curta <img src=x onerror=alert(1)></p>',complementary_html:'<p>Texto <img src=x onerror=alert(1)></p>'},category:{version:0,id:null,path:[]}};
 const {dom,document:d,requests}=await setup({products:[product],categories:[{id:'c1',path:'Malas',status:'active'}]});dom.window.HTMLElement.prototype.scrollIntoView=()=>{};
 d.querySelector('nav [data-page=products]').click();d.querySelector('[data-edit-product]').click();
 const form=d.querySelector('#product-edit-form');
 for(const gone of ['#product-dun-body','[name=dun_code]','[data-dun-add]','#product-tags','[name=product_tag_input]','[name=external_link]','[name=video_url]','[name=notes]','[data-rich-editor=complementary_html]','[data-product-price-lists]','[data-product-details-history]','.product-history-action','.product-fold','[name=product_category]'])assert.equal(form.querySelector(gone),null,gone);
 assert.doesNotMatch(form.textContent,/Código DUN|Listas de preço|Descrição complementar|Link Externo|Vídeo|Observações|Histórico do cadastro|Pedidos registrados preservam|Peso anterior/);
 // Fica a Descrição curta, igual a hoje (o editor limpa o que não é texto).
 assert.equal(d.querySelector('[data-rich-editor=short_description_html] [data-rich-body] img'),null);
 fecharCadastro(d,{mexe:true});await ticks();
 const sent=requests[0];assert.equal(sent.kind,'product.update');const data=sent.payload.data;
 for(const k of ['dun','tags','notes','external_link','video_url','complementary_html','description','stock_min','stock_max','crossdocking','location'])assert.equal(k in data,false,k);
 assert.equal(data.short_description_html,'<p>Curta </p>');
 assert.equal(data.width_cm,'30.000');assert.equal(data.height_cm,null);assert.equal(data.length_cm,null);assert.equal(data.dimension_unit,'m');assert.equal('weight_kg' in data,false);
 assert.equal(data.condition,'unspecified');assert.equal(data.production,'');assert.equal(data.free_shipping,null);
 assert.equal('category' in sent.payload,false);
});

test('source mode of the short description cannot inject script through the editor',async()=>{
 const product={sku:'demo.aparelho',name:'Aparelho',kind:'simple',components:[],balances:[],details:{version:0,status:'active',dun:[],tags:[]}};
 const {dom,document:d,requests}=await setup({products:[product]});dom.window.HTMLElement.prototype.scrollIntoView=()=>{};
 d.querySelector('nav [data-page=products]').click();d.querySelector('[data-edit-product]').click();
 const editor=d.querySelector('[data-rich-editor=short_description_html]');editor.querySelector('[data-rich-action=source]').click();
 editor.querySelector('[data-rich-source]').value='<p style="text-align: center; position: fixed" onclick="x()">Oi<script>alert(1)</script></p><a href="javascript:alert(1)">Link</a>';
 editor.querySelector('[data-rich-source]').dispatchEvent(new dom.window.Event('input',{bubbles:true}));
 editor.querySelector('[data-rich-action=source]').click();
 const body=editor.querySelector('[data-rich-body]');assert.equal(body.querySelector('script'),null);assert.equal(body.querySelector('a'),null);assert.equal(body.querySelector('p').getAttribute('style'),'text-align: center');assert.equal(body.querySelector('p').getAttribute('onclick'),null);assert.match(editor.querySelector('[data-rich-count]').textContent,/^6 caracteres/);
 fecharCadastro(d);await ticks();
 assert.equal(requests[0].payload.data.short_description_html,'<p style="text-align: center">Oi</p>Link');
});


const catalogRows=[
 {sku:'a.ativo',name:'Mala azul',kind:'simple',position:1,components:[],price:'10',cost_price:null,balances:[{depot:'geral',physical:'5',reserved:'0',available:'5'}],details:{version:1,status:'active',tags:['MALA'],brand:'Sorriso',stock_min:'9'},images:{rows:[{id:'i',url:'/x.png',alt:''}]},tax:{data:{ncm:'42021200',item_type:'00'}},suppliers:{rows:[{code:'F1',contact:{name:'Fornecedor Um'}}]},category:{id:'c1'}},
 {sku:'b.zero',name:'Fone',kind:'simple',position:2,components:[],price:'20',cost_price:null,balances:[{depot:'geral',physical:'0',reserved:'0',available:'0'}],details:{version:0,status:'inactive',tags:[]},images:{rows:[]},tax:{data:{ncm:''}},suppliers:{rows:[]},category:{id:null}},
 {sku:'c.kit',name:'Kit',kind:'kit',position:3,components:[{sku:'a.ativo',quantity:'1'}],structure:{components:[{sku:'a.ativo',quantity:'1'}]},price:'30',cost_price:null,balances:[{depot:'geral',physical:'5',reserved:null,available:'5'}],details:{version:0,status:'active',tags:[]}},
 {sku:'d.serv',name:'Conserto',kind:'service',position:4,components:[],price:'50',cost_price:null,balances:[],details:{version:2,status:'active',tags:[]}},
 {sku:'e.del',name:'Velho',kind:'simple',position:5,components:[],price:'1',cost_price:null,balances:[],details:{version:3,status:'deleted',tags:[]}},
];
const listed=d=>[...d.querySelectorAll('[data-product-select]')].map(i=>i.dataset.productSelect);
async function catalogPage(overrides={}){const context=await setup({products:catalogRows,categories:[{id:'c1',path:'Malas',status:'active'}],...overrides});context.dom.window.HTMLElement.prototype.scrollIntoView=()=>{};context.document.querySelector('nav [data-page=products]').click();return context;}
// M-30: the bar's helpers. Open a menu, the labels of its options, check exactly these options.
const barButton=(d,key)=>d.querySelector(`[data-catalog-menu="${key}"]`);
function openMenu(d,key){if(!d.querySelector(`[data-catalog-menu-box="${key}"]`))barButton(d,key).click();return d.querySelector(`[data-catalog-menu-box="${key}"]`);}
const menuLabels=(d,key)=>[...openMenu(d,key).querySelectorAll('label')].map(l=>l.textContent.trim());
function onlyThese(dom,d,key,labels){
 openMenu(d,key).querySelector(`[data-catalog-none="${key}"]`).click();
 for(const label of labels){const box=[...openMenu(d,key).querySelectorAll('label')].find(l=>l.textContent.trim()===label).querySelector('input');box.checked=true;box.dispatchEvent(new dom.window.Event('change',{bubbles:true}));}
}
function allOf(d,key){openMenu(d,key).querySelector(`[data-catalog-all="${key}"]`).click();}
function searchFor(dom,d,text){const form=d.querySelector('#catalog-search');form.querySelector('[name=query]').value=text;form.dispatchEvent(new dom.window.Event('submit',{bubbles:true,cancelable:true}));}

const barRows=[
 {sku:'dg105.sp',name:'Celular A',kind:'simple',position:1,components:[],price:'10',balances:[{depot:'geral',physical:'5',reserved:'0',available:'5'}],details:{version:1,status:'active'},category:{id:'c1'}},
 {sku:'dg105.sp+a001.sp',name:'Kit A',kind:'kit',position:2,components:[{sku:'dg105.sp',quantity:'1'}],price:'20',balances:[{depot:'geral',physical:'0',reserved:null,available:'0'}],details:{version:0,status:'active'},category:{id:'c2'}},
 {sku:'a001.pi',name:'Mala B',kind:'simple',position:3,components:[],price:'30',balances:[{depot:'geral',physical:'0',reserved:'2',available:'-2'}],details:{version:0,status:'inactive'},category:{id:'c3'}},
 {sku:'x.semtag',name:'Conserto',kind:'service',position:4,components:[],price:'40',balances:[],details:{version:0,status:'active'}},
 {sku:'v.cat',name:'Coisa velha',kind:'simple',position:5,components:[],price:'50',balances:[{depot:'geral',physical:'3',reserved:'0',available:'3'}],details:{version:0,status:'active',gtin:'7891234567895'},category:{id:'c4'}},
 {sku:'e.del.sp',name:'Excluído',kind:'simple',position:6,components:[],price:'1',balances:[],details:{version:3,status:'deleted'}},
];
const barCategories=[{id:'c1',name:'Celular',path:'Celular',status:'active'},{id:'c2',name:'Celular Kit',path:'Celular Kit',status:'active'},{id:'c3',name:'MALA',path:'MALA',status:'active'},{id:'c4',name:'Velha',path:'Velha',status:'active'}];
async function barPage(lists,products=barRows){
 const context=await setup({products,categories:barCategories});
 const {dom}=context,before=dom.window.fetch;context.asked=[];
 dom.window.fetch=async(url,options)=>{if(String(url)==='/api/produto-cadastros/listas'){context.asked.push([url,options]);return lists?{ok:true,status:200,json:async()=>lists}:{ok:false,status:404,json:async()=>({})};}return before(url,options);};
 context.document.querySelector('nav [data-page=products]').click();await new Promise(r=>setTimeout(r,0));
 return context;
}
// M-40: "N produtos · N selecionados" fica no fim da barra (era o painel da direita, que saiu).
const barCount=d=>d.querySelector('#catalog-search [data-product-count]').textContent.replace('×','').trim();
const railCount=d=>barCount(d).match(/^([\d.]+) produtos?/)[1].replace(/\./g,'');

test('M-30: one bar — search, Estoque, Tags, Categoria, Situação — and nothing of the old funnel',async()=>{
 const {document:d,asked}=await barPage();
 const bar=d.querySelector('#catalog-search.catalog-bar');assert.ok(bar);
 assert.equal(bar.querySelector('[name=query]').placeholder,'Buscar por SKU ou nome...');
 assert.ok(bar.querySelector('.catalog-bar-search svg.catalog-bar-lupa'),'lupa à esquerda');
 assert.deepEqual([...bar.querySelectorAll('[data-catalog-menu]')].map(b=>b.textContent.trim()),['Estoque','Tags','Categoria','Situação']);
 for(const gone of ['[data-catalog-filter-toggle]','#catalog-filter','.catalog-filter','.catalog-chips','[aria-label="Filtro de período"]','.filter-caption','[data-catalog-filter-reset]'])assert.equal(d.querySelector(gone),null,gone);
 assert.doesNotMatch(d.getElementById('content').textContent,/Últimos Incluídos|Excluídos|Filtrar/);
 // Tudo marcado = a lista de hoje: ativos e inativos, últimos incluídos primeiro, sem os excluídos.
 assert.deepEqual(listed(d),['v.cat','x.semtag','a001.pi','dg105.sp+a001.sp','dg105.sp']);
 assert.equal(railCount(d),'5');
 // As listas de Tags e Categoria vêm do DaVinci; sem resposta, as do pedido.
 assert.equal(asked.length,1);assert.equal(asked[0][1].credentials,'same-origin');
 assert.deepEqual(menuLabels(d,'stock'),['Negativo','Positivo','Zerado']);
 assert.deepEqual(menuLabels(d,'tag'),['.cd','.ci','.pi','.ra','.sa','.sp','Sem tag']);
 assert.deepEqual(menuLabels(d,'category'),['Acessórios','Celular','Celular Kit','Eletro','Eletro Kit','Insumos','Mala','Mala Kit','Sem categoria']);
 assert.deepEqual(menuLabels(d,'situation'),['Ativo','Inativo']);
 const box=openMenu(d,'situation');
 assert.deepEqual([...box.querySelectorAll('.catalog-bar-menu-head button')].map(b=>b.textContent),['Marcar todas','Limpar']);
 assert.ok([...box.querySelectorAll('input[type=checkbox]')].every(i=>i.checked),'tudo marcado ao abrir');
 assert.equal(d.querySelectorAll('.catalog-bar-menu').length,1,'uma caixinha aberta por vez');
});

test('M-30: each filter by checkboxes, the count on the button, and all of them with the search',async()=>{
 const {dom,document:d}=await barPage();
 const cases=[
  ['stock',['Negativo'],['a001.pi']],
  ['stock',['Positivo'],['v.cat','dg105.sp']],
  ['stock',['Zerado'],['x.semtag','dg105.sp+a001.sp']],
  ['tag',['.sp'],['dg105.sp+a001.sp','dg105.sp']],
  ['tag',['.pi'],['a001.pi']],
  ['tag',['Sem tag'],['v.cat','x.semtag']],
  ['category',['Celular'],['dg105.sp']],
  ['category',['Mala'],['a001.pi']],
  ['category',['Sem categoria'],['v.cat','x.semtag']],
  ['category',['Celular','Celular Kit'],['dg105.sp+a001.sp','dg105.sp']],
  ['situation',['Inativo'],['a001.pi']],
  ['situation',['Ativo'],['v.cat','x.semtag','dg105.sp+a001.sp','dg105.sp']],
 ];
 for(const [key,labels,expected] of cases){
  onlyThese(dom,d,key,labels);
  assert.deepEqual(listed(d),expected,`${key}: ${labels}`);
  assert.equal(barButton(d,key).textContent.trim(),`${{stock:'Estoque',tag:'Tags',category:'Categoria',situation:'Situação'}[key]} (${labels.length})`);
  assert.equal(railCount(d),String(expected.length),'Quantidade de Produtos acompanha o filtro');
  allOf(d,key);assert.equal(barButton(d,key).textContent.trim(),{stock:'Estoque',tag:'Tags',category:'Categoria',situation:'Situação'}[key]);
 }
 // Limpar tudo num filtro = nada passa.
 openMenu(d,'tag').querySelector('[data-catalog-none="tag"]').click();assert.deepEqual(listed(d),[]);assert.equal(barButton(d,'tag').textContent.trim(),'Tags (0)');allOf(d,'tag');
 // Somam entre si e com a busca.
 onlyThese(dom,d,'situation',['Ativo']);onlyThese(dom,d,'tag',['.sp']);
 assert.deepEqual(listed(d),['dg105.sp+a001.sp','dg105.sp']);
 searchFor(dom,d,'a001');assert.deepEqual(listed(d),['dg105.sp+a001.sp']);
 searchFor(dom,d,'celular');assert.deepEqual(listed(d),['dg105.sp']);
 allOf(d,'situation');allOf(d,'tag');
 // Nome, SKU e (como antes) GTIN.
 searchFor(dom,d,'7891234567895');assert.deepEqual(listed(d),['v.cat']);
 searchFor(dom,d,'MALA b');assert.deepEqual(listed(d),['a001.pi']);
 searchFor(dom,d,'');assert.equal(listed(d).length,5);
});

test('M-30: lists from Cadastros › Produtos, live search, selection and closing the menu',async()=>{
 const {dom,document:d,asked}=await barPage({categorias:['Mala','Celular','Nova'],tags_envio:['.us','.sp']});
 assert.equal(asked.length,1);
 assert.deepEqual(menuLabels(d,'tag'),['.sp','.us','Sem tag'],'ordem alfabética, Sem tag por último');
 assert.deepEqual(menuLabels(d,'category'),['Celular','Mala','Nova','Sem categoria']);
 // Celular Kit saiu da lista oficial: o kit cai em Sem categoria (o produto não perde nada no ERP).
 onlyThese(dom,d,'category',['Sem categoria']);assert.deepEqual(listed(d),['v.cat','x.semtag','dg105.sp+a001.sp']);
 onlyThese(dom,d,'tag',['Sem tag']);assert.deepEqual(listed(d),['v.cat','x.semtag'],'.pi não está mais na lista');
 // Seleção: filtrar limpa a seleção; "todos" marca só os filtrados.
 const all=d.getElementById('products-all');all.checked=true;all.dispatchEvent(new dom.window.Event('change',{bubbles:true}));
 assert.match(barCount(d),/· 2 selecionados$/);
 allOf(d,'tag');
 assert.match(barCount(d),/· 0 selecionados$/);
 allOf(d,'category');
 // Busca enquanto digita, sem perder o campo.
 const input=d.querySelector('#catalog-search [name=query]');input.focus();input.value='dg105';input.dispatchEvent(new dom.window.Event('input',{bubbles:true}));
 await new Promise(r=>setTimeout(r,320));
 assert.deepEqual(listed(d),['dg105.sp+a001.sp','dg105.sp']);
 assert.equal(d.activeElement,d.querySelector('#catalog-search [name=query]'));assert.equal(d.activeElement.value,'dg105');
 // Fecha clicando fora e com Esc; a escolha continua.
 onlyThese(dom,d,'stock',['Positivo']);assert.ok(d.querySelector('[data-catalog-menu-box="stock"]'));
 d.querySelector('.product-list table').click();assert.equal(d.querySelector('.catalog-bar-menu'),null);
 assert.equal(barButton(d,'stock').getAttribute('aria-expanded'),'false');
 openMenu(d,'stock');d.dispatchEvent(new dom.window.KeyboardEvent('keydown',{key:'Escape',bubbles:true}));assert.equal(d.querySelector('.catalog-bar-menu'),null);
 assert.deepEqual(listed(d),['dg105.sp']);assert.equal(barButton(d,'stock').textContent.trim(),'Estoque (1)');
});

test('M-30 revisão: a tag ou categoria nova de Cadastros › Produtos chega sem clicar em Atualizar',async()=>{
 // O quadro fica carregado enquanto a pessoa anda pelo DaVinci (ErpTelas.vue, v-show). O admin
 // cadastra '.us' em Cadastros › Produtos e volta: a lista nova vem com o state seguinte (o de
 // cada minuto no modo consulta, ou o Atualizar) e também quando a pessoa volta ao quadro (foco).
 const lists={categorias:['Celular'],tags_envio:['.sp']};
 const {dom,document:d,asked}=await barPage(lists,[...barRows,{sku:'n1.us',name:'Nova',kind:'simple',position:7,components:[],price:'1',balances:[{depot:'geral',physical:'1',reserved:'0',available:'1'}],details:{version:0,status:'active'}}]);
 assert.equal(asked.length,1);
 assert.deepEqual(menuLabels(d,'tag'),['.sp','Sem tag']);
 onlyThese(dom,d,'tag',['Sem tag']);assert.ok(listed(d).includes('n1.us'),'antes da tag existir, n1.us é Sem tag');allOf(d,'tag');
 lists.tags_envio=['.sp','.us'];
 await dom.window.eval('refresh()');await new Promise(r=>setTimeout(r,0));
 assert.equal(asked.length,2,'um state novo lê as listas de novo');
 assert.deepEqual(menuLabels(d,'tag'),['.sp','.us','Sem tag']);
 onlyThese(dom,d,'tag',['Sem tag']);assert.ok(!listed(d).includes('n1.us'),'com a tag cadastrada, n1.us sai de Sem tag');
 onlyThese(dom,d,'tag',['.us']);assert.deepEqual(listed(d),['n1.us']);allOf(d,'tag');
 // Voltar ao quadro (foco na janela dele) também lê; sem mudança, não redesenha.
 lists.categorias=['Celular','Nova'];
 dom.window.dispatchEvent(new dom.window.Event('focus'));await new Promise(r=>setTimeout(r,0));
 assert.equal(asked.length,3);
 assert.deepEqual(menuLabels(d,'category'),['Celular','Nova','Sem categoria']);
 const box=d.querySelector('[data-catalog-menu-box="category"]');
 dom.window.dispatchEvent(new dom.window.Event('focus'));await new Promise(r=>setTimeout(r,0));
 assert.equal(asked.length,4);assert.equal(d.querySelector('[data-catalog-menu-box="category"]'),box,'lista igual: a tela não é redesenhada');
 // Quem está digitando na busca não perde o campo: a lista nova fica para o próximo desenho.
 lists.tags_envio=['.sp','.us','.zz'];
 const input=d.querySelector('#catalog-search [name=query]');input.focus();
 dom.window.dispatchEvent(new dom.window.Event('focus'));await new Promise(r=>setTimeout(r,0));
 assert.equal(asked.length,5);assert.equal(d.activeElement,input);
 input.blur();assert.deepEqual(menuLabels(d,'tag'),['.sp','.us','.zz','Sem tag']);
});

test('M-30 revisão: a seleção de várias páginas sai de uma vez pelo × da barra, como antes',async()=>{
 // O × (M-30) ficou junto da contagem "N produtos · N selecionados" do fim da barra (M-40), só
 // quando há seleção; "Selecionar todos" marca os da página.
 const rows=Array.from({length:150},(_,i)=>({sku:`s${i}.sp`,name:'Produto '+i,kind:'simple',position:i,components:[],price:'1',balances:[{depot:'geral',physical:'1',reserved:'0',available:'1'}],details:{version:0,status:'active'}}));
 const {dom,document:d}=await barPage(null,rows);
 const chip=()=>d.querySelector('#catalog-search [data-product-selection-clear]');
 assert.equal(chip(),null,'sem seleção, a barra é só Buscar | Estoque | Tags | Categoria | Situação');
 const all=()=>{const box=d.getElementById('products-all');box.checked=true;box.dispatchEvent(new dom.window.Event('change',{bubbles:true}));};
 all();
 d.querySelector('[data-catalog-offset="100"]').click();
 const one=d.querySelector('[data-product-select]');one.checked=true;one.dispatchEvent(new dom.window.Event('change',{bubbles:true}));
 assert.match(barCount(d),/· 101 selecionados$/);
 assert.equal(barCount(d),'150 produtos · 101 selecionados');
 assert.equal(chip().getAttribute('aria-label'),'Limpar seleção');
 chip().click();
 assert.match(barCount(d),/· 0 selecionados$/);
 assert.equal(chip(),null);assert.ok([...d.querySelectorAll('[data-product-select]')].every(i=>!i.checked));
 assert.equal(d.querySelector('[data-product-delete]').disabled,true);
 // Um só: singular.
 const first=d.querySelector('[data-product-select]');first.checked=true;first.dispatchEvent(new dom.window.Event('change',{bubbles:true}));
 assert.equal(barCount(d),'150 produtos · 1 selecionado');
});

test('M-30: the example of the request (2.753 products, base of 23/11) counts the same on the bar',async()=>{
 // A base sintética com a distribuição que o pedido conferiu: o que a barra conta tem de bater.
 const spread=(pairs)=>pairs.flatMap(([value,n])=>Array(n).fill(value));
 const status=spread([['inactive',249],['active',2504]]);
 const stock=spread([['0',976],['3',1777]]);
 const category=spread([['Celular Kit',1346],['Mala Kit',584],['Mala',441],['Celular',178],['Acessórios',46],['Insumos',42],['Eletro',19],[null,97]]);
 const ending=spread([['.pi',705],['.sp',639],['.ci',133],['.ra',120],['.cd',38],['.sa',8],['',1110]]);
 assert.deepEqual([status,stock,category,ending].map(a=>a.length),[2753,2753,2753,2753]);
 const ids=Object.fromEntries(['Acessórios','Celular','Celular Kit','Eletro','Eletro Kit','Insumos','Mala','Mala Kit'].map((n,i)=>[n,'k'+i]));
 // Misturado (passos diferentes) para nenhuma fatia coincidir com outra.
 const products=Array.from({length:2753},(_,i)=>({sku:`p${i}${ending[(i*7)%2753]}`,name:'Produto '+i,kind:'simple',position:i,components:[],price:'1',balances:[{depot:'geral',physical:stock[(i*11)%2753],reserved:'0',available:stock[(i*11)%2753]}],details:{version:0,status:status[(i*13)%2753]},...(category[(i*17)%2753]?{category:{id:ids[category[(i*17)%2753]]}}:{})}));
 const categories=Object.entries(ids).map(([name,id])=>({id,name,path:name,status:'active'}));
 const {dom,document:d}=await setup({products,categories});
 d.querySelector('nav [data-page=products]').click();await new Promise(r=>setTimeout(r,0));
 const counted=(key,label)=>{onlyThese(dom,d,key,[label]);const n=railCount(d);allOf(d,key);return n;};
 assert.equal(railCount(d),'2753');
 assert.deepEqual([counted('situation','Inativo'),counted('situation','Ativo')],['249','2504']);
 assert.deepEqual([counted('stock','Zerado'),counted('stock','Positivo'),counted('stock','Negativo')],['976','1777','0']);
 assert.deepEqual([counted('category','Celular'),counted('category','Sem categoria'),counted('category','Eletro Kit')],['178','97','0']);
 assert.deepEqual([counted('tag','.sp'),counted('tag','.pi'),counted('tag','Sem tag')],['639','705','1110']);
});

// M-40…M-47 (Produtos 2, 25/11/2026): a lista limpa, Excel/Atualizar/Configuração na barra e o
// estoque do produto à direita, com Incluir e Transferir. Rotas do DaVinci e do ERP respondidas aqui.
const p2Name='Uranyx F105 12.64 - Preto + cartão 64GB';
const p2Rows=[
 {sku:'dg019.ra',name:p2Name,kind:'simple',position:9,components:[],price:'800',cost_price:'630.0000',balances:[{depot:'geral',physical:'98',reserved:'3',available:'95'}],details:{version:4,status:'active'},category:{id:'c1'}},
 {sku:'dg019.sp',name:'Uranyx F105 SP',kind:'simple',position:8,components:[],price:'560',balances:[{depot:'geral',physical:'57',reserved:'0',available:'57'}],details:{version:1,status:'active'},category:{id:'c1'}},
 {sku:'dg019.ci',name:'Uranyx F105 CI',kind:'simple',position:7,components:[],price:'1',cost_price:'0.0000',balances:[{depot:'geral',physical:'2',reserved:'0',available:'2'}],details:{version:0,status:'inactive'},category:{id:'c1'}},
 {sku:'dg019.ra+a001.ra',name:'Kit F105',kind:'kit',position:6,components:[{sku:'dg019.ra',quantity:'1'},{sku:'a001.sp',quantity:'1'}],price:'900',balances:[{depot:'geral',physical:'4',reserved:null,available:'4'}],details:{version:0,status:'active'},category:{id:'c2'}},
 {sku:'dg108.ra',name:'Outro aparelho',kind:'simple',position:5,components:[],price:'10',balances:[{depot:'geral',physical:'1',reserved:'0',available:'1'}],details:{version:0,status:'active'},category:{id:'c1'}},
 {sku:'dg020.sp',name:'Celular zerado',kind:'simple',position:4,components:[],price:'20',balances:[{depot:'geral',physical:'0',reserved:'0',available:'0'}],details:{version:0,status:'active'},category:{id:'c1'}},
 {sku:'a001.sp',name:'Mala SP',kind:'simple',position:3,components:[],price:'30',balances:[{depot:'geral',physical:'4',reserved:'0',available:'4'}],details:{version:0,status:'active'},category:{id:'c3'}},
 {sku:'z2819',name:'Sem tag',kind:'simple',position:2,components:[],price:null,balances:[{depot:'geral',physical:'0',reserved:'0',available:'0'}],details:{version:0,status:'active'}},
 {sku:'x.serv',name:'Conserto',kind:'service',position:1,components:[],price:'40',balances:[],details:{version:0,status:'active'}},
 {sku:'e.del.sp',name:'Excluído',kind:'simple',position:10,components:[],price:'1',balances:[],details:{version:3,status:'deleted'},category:{id:'c1'}},
];
const p2Categories=[{id:'c1',name:'Celular',path:'Celular',status:'active'},{id:'c2',name:'Celular Kit',path:'Celular Kit',status:'active'},{id:'c3',name:'Mala',path:'Mala',status:'active'}];
const p2Moves={items:[
 {created_at:'2026-11-25T00:09:00Z',physical_delta:'0',reserved_delta:'1',reason:'Espelho do Bling',kind:'bling.mirror',depot:'geral',unit_cost:null},
 {created_at:'2026-11-24T14:44:00Z',physical_delta:'-5',reserved_delta:'-5',reason:'Espelho do Bling',kind:'bling.mirror',depot:'geral',unit_cost:null},
 {created_at:'2026-11-05T12:00:00Z',physical_delta:'10',reserved_delta:'0',reason:'saldo e reserva de abertura',kind:'catalog.bootstrap',depot:'geral',unit_cost:'5'},
],total:3,entries:'220',exits:'122',bling:{reserved:'3',available:'95'},sku:'dg019.ra',depot:''};
const tick=async(n=4)=>{for(let i=0;i<n;i++)await new Promise(r=>setImmediate(r));};
// routes: {caminho: resposta | (corpo, chamada) => resposta}; resposta {status, body} ou Error (sem resposta).
// Caminho terminado em * vale para o que começa com ele (o exato ganha). beforeOpen(window): antes de
// abrir Produtos (ex.: o que o navegador já guardava, como depois de recarregar a página).
// me (M-231): quem a tela sabe que é (state.me, atrás da porta de acesso); sem ele, não sabe.
async function p2Page({products=p2Rows,categories=p2Categories,consulta,me,routes={},beforeOpen,beforeLoad}={}){
 const context=await setup({products,categories,...(consulta?{consulta}:{}),...(me!==undefined?{me}:{})},undefined,{before:beforeLoad});
 const {dom}=context,before=dom.window.fetch;context.calls=[];
 dom.window.fetch=async(url,options={})=>{
  const u=String(url),call={url:u,path:u.split('?')[0],method:options.method||'GET',headers:options.headers||{},credentials:options.credentials,body:options.body?JSON.parse(options.body):undefined};
  context.calls.push(call);
  const route=routes[call.path]??Object.entries(routes).find(([k])=>k.endsWith('*')&&call.path.startsWith(k.slice(0,-1)))?.[1];
  if(route){const reply=typeof route==='function'?await route(call.body,call):route;if(reply instanceof Error)throw reply;return {ok:(reply.status||200)<400,status:reply.status||200,json:async()=>reply.body};}
  if(u==='/api/produto-cadastros/listas')return {ok:false,status:404,json:async()=>({})};
  return before(url,options);
 };
 dom.window.HTMLElement.prototype.scrollIntoView=()=>{};
 if(beforeOpen)beforeOpen(dom.window);
 context.document.querySelector('nav [data-page=products]').click();await tick();
 context.pick=sku=>{const box=context.document.querySelector(`[data-product-select="${sku}"]`);box.checked=true;box.dispatchEvent(new dom.window.Event('change',{bubbles:true}));};
 context.submit=form=>form.dispatchEvent(new dom.window.Event('submit',{bubbles:true,cancelable:true}));
 context.change=(el,value)=>{if(typeof value==='boolean')el.checked=value;else el.value=value;el.dispatchEvent(new dom.window.Event('change',{bubbles:true}));};
 context.called=path=>context.calls.filter(c=>c.path===path);
 return context;
}
const field=(form,name)=>form.querySelector(`[name=${name}]`);
const cellsOf=row=>[...row.querySelectorAll('th,td')].map(c=>c.textContent.trim());
// M-255 (02/12/2026): a caixinha "Tabela de estoque" do Layout ligada neste navegador (o quadro da direita
// sempre à vista, como antes da M-255). Os testes que contam com o quadro sempre à vista começam assim.
const tabelaEstoqueLigada=win=>win.localStorage.setItem('erp.produtos2.tabela_estoque','1');

test('M-40/M-113/M-114: Produtos list like the Tabela de Preços grid — Cor, Código, Custo and Estoque at first, nothing of the old rail and tools',async()=>{
 const {dom,document:d}=await p2Page();
 assert.equal(d.body.dataset.screen,'products');assert.equal(d.body.dataset.productsTab,'products');
 assert.equal(d.getElementById('action-rail').innerHTML,'','sem painel da direita');
 for(const gone of ['.sales-list-tools','[aria-label="Recarregar produtos"]','[data-product-print]','[data-product-density]','.row-logistics','.row-menu','.product-image','.product-price','[data-stock-product]'])assert.equal(d.querySelector(`.product-list ${gone}`),null,gone);
 const table=d.querySelector('.product-list .p2-split-list table.p2-grid');
 // M-113: Preço vira Custo (o cost_price do cadastro, no mesmo lugar); M-114: Cor logo depois da Descrição.
 // M-200 (30/11/2026): a Condição vem antes da Cor, logo depois da Descrição, ligada no padrão.
 // Modelo da mala (30/11/2026): Modelo entra nas colunas do padrão, depois do Código.
 // M-212 (01/12/2026): "Produto modelo" entra no padrão logo antes da Cor e a Modelo vira "Modelo do certificado".
 assert.deepEqual(cellsOf(table.querySelector('thead tr')),['','Descrição','Condição','Produto modelo','Cor','Código','Modelo do certificado','Custo','Estoque']);
 assert.deepEqual([...table.querySelectorAll('thead th')].map(th=>th.className),['p2-check','','p2-num','p2-num','p2-num','p2-num','p2-num','p2-num','p2-num']);
 assert.deepEqual([...table.querySelectorAll('col')].map(c=>c.className),['p2-col-check','','p2-col-condicao','p2-col-produto_modelo','p2-col-cor','p2-col-code','p2-col-model','p2-col-cost','p2-col-stock']);
 const row=d.querySelector('[data-product-select="dg019.ra"]').closest('tr');
 assert.deepEqual(cellsOf(row),['',p2Name,'—','—','—','dg019.ra','—','630,00','95'],'sem resposta do DaVinci: "—" (M-363: vazio, em toda coluna); Custo = cost_price');
 assert.equal(row.querySelector('.p2-name').dataset.editProduct,'dg019.ra','o nome abre o cadastro');
 assert.equal(row.querySelector('td:last-child button.p2-stock').dataset.stockSide,'dg019.ra','o número do Estoque é o botão do estoque');
 // Inativo sem o "Inativo" embaixo do nome; serviço sem botão; sem a frase do rodapé; o paginador fica.
 assert.deepEqual(cellsOf(d.querySelector('[data-product-select="dg019.ci"]').closest('tr')),['','Uranyx F105 CI','—','—','—','dg019.ci','—','0,00','2'],'custo 0 = 0,00');
 assert.deepEqual(cellsOf(d.querySelector('[data-product-select="dg019.sp"]').closest('tr')).slice(5),['dg019.sp','—','—','57'],'sem custo: "—", como o Preço sem preço');
 assert.equal(d.querySelector('[data-product-select="x.serv"]').closest('tr').querySelector('td:last-child').textContent,'—');
 assert.equal(d.querySelector('[data-product-select="x.serv"]').closest('tr').querySelector('td:last-child button'),null);
 assert.doesNotMatch(d.querySelector('.product-list').textContent,/Inativo|Estoque = disponível próprio|Kit virtual · capacidade/);
 assert.match(d.querySelector('.product-list .reference-pager').textContent,/1–9 de 9/);
 // A barra: os filtros, Excel, Atualizar, Configuração e, no fim, Selecionar todos, lixeira e contagem.
 const bar=d.querySelector('#catalog-search');
 const labels=[...bar.querySelectorAll(':scope > .catalog-bar-filter > button, :scope > button, :scope > .catalog-bar-end > *')].map(b=>b.getAttribute('aria-label')||b.textContent.trim());
 // M-231: Incluir entre Configuração e Selecionar todos.
 assert.deepEqual(labels,['Estoque','Tags','Categoria','Situação','Layout','Excel','Atualizar','Configuração','Incluir','Selecionar todos','Excluir selecionados','9 produtos · 0 selecionados']);
 assert.deepEqual([...bar.querySelectorAll('[data-catalog-menu]')].map(b=>b.dataset.catalogMenu),['stock','tag','category','situation']);
 assert.ok(bar.querySelector('[data-products-refresh]').classList.contains('catalog-bar-primary'),'Atualizar azul');
 assert.equal(bar.querySelectorAll('[data-products-refresh] svg').length,1,'Atualizar sem setinha');
 assert.equal(bar.querySelectorAll('[data-bar-menu=excel] svg').length,2,'Excel: download e setinha');
 assert.equal(bar.querySelectorAll('[data-bar-menu=config] svg').length,2,'Configuração: engrenagem e setinha');
 assert.equal(bar.querySelectorAll('[data-bar-menu=incluir] svg').length,2,'Incluir: o "+" e a setinha');
 // Selecionar todos marca a página; a contagem acompanha.
 const all=d.getElementById('products-all');all.checked=true;all.dispatchEvent(new dom.window.Event('change',{bubbles:true}));
 assert.equal(barCount(d),'9 produtos · 9 selecionados');assert.ok(d.getElementById('products-all').checked);
 // A aba Anúncios: sem o painel; o Atualizar do canto continua lá.
 d.querySelector('[data-products-view=listings]').click();
 assert.equal(d.body.dataset.productsTab,'listings');assert.equal(d.getElementById('action-rail').innerHTML,'');
 d.querySelector('[data-products-view=products]').click();
 d.querySelector('[data-edit-product="dg019.ra"]').click();
 assert.equal(d.body.dataset.productEditor,'true');assert.equal(d.body.dataset.productsTab,'');assert.equal(d.getElementById('action-rail').innerHTML,'','M-110: o cadastro também sem o painel da direita');
});

test('M-41: Atualizar on the bar reads the state again, like the old one in the corner',async()=>{
 const {document:d,calls}=await p2Page();
 const states=()=>calls.filter(c=>c.path==='/api/erp-local/state').length,before=states();
 d.querySelector('#catalog-search [data-products-refresh]').click();await tick();
 assert.equal(states(),before+1);
 assert.ok(d.querySelector('#catalog-search'),'a tela continua a mesma');
});

// O .xlsx é um zip "stored": lê cada parte, confere o CRC32 e devolve as linhas da planilha.
function readXlsx(bytes){
 const zlib=require('node:zlib'),view=new DataView(bytes.buffer,bytes.byteOffset,bytes.byteLength),files={};
 let at=0;
 while(view.getUint32(at,true)===0x04034b50){
  assert.equal(view.getUint16(at+8,true),0,'stored');
  const crc=view.getUint32(at+14,true),size=view.getUint32(at+18,true),nameLen=view.getUint16(at+26,true),extra=view.getUint16(at+28,true);
  const name=Buffer.from(bytes.subarray(at+30,at+30+nameLen)).toString('utf8'),data=Buffer.from(bytes.subarray(at+30+nameLen+extra,at+30+nameLen+extra+size));
  assert.equal(zlib.crc32(data),crc,`CRC de ${name}`);files[name]=data.toString('utf8');at+=30+nameLen+extra+size;
 }
 const end=bytes.length-22;assert.equal(view.getUint32(end,true),0x06054b50,'fim do zip');assert.equal(view.getUint16(end+10,true),Object.keys(files).length);
 assert.equal(view.getUint32(end+16,true),at,'diretório central logo depois das partes');
 for(const part of ['[Content_Types].xml','_rels/.rels','xl/workbook.xml','xl/_rels/workbook.xml.rels','xl/worksheets/sheet1.xml','xl/styles.xml'])assert.ok(files[part],part);
 const unxml=t=>t.replace(/&lt;/g,'<').replace(/&gt;/g,'>').replace(/&quot;/g,'"').replace(/&amp;/g,'&');
 const rows=[...files['xl/worksheets/sheet1.xml'].matchAll(/<row r="(\d+)">(.*?)<\/row>/g)].map(([,,cells])=>{
  const row=Array(10).fill(null);
  for(const [,col,attrs,text,num] of cells.matchAll(/<c r="([A-Z]+)\d+"([^>]*)>(?:<is><t[^>]*>(.*?)<\/t><\/is>|<v>(.*?)<\/v>)<\/c>/g)){row[col.charCodeAt(0)-65]=text!==undefined?unxml(text):Number(num);if(num!==undefined)assert.doesNotMatch(attrs,/t="/,'número sem tipo de texto');}
  // Modelo da mala (30/11/2026): as colunas depois da décima (Modelo, Modelo China, Cor China) só
  // aparecem na linha que as tem preenchidas; um buraco antes da última preenchida é célula vazia (null).
  for(let i=0;i<row.length;i++)if(row[i]===undefined)row[i]=null;
  return row;
 });
 return {files,rows};
}
// page: a lista já aberta (ex.: com o DaVinci respondendo Cor e Condição); sem ela, a do p2Page.
async function excelPage(page){
 const context=page||await p2Page();const {dom}=context;context.downloads=[];
 dom.window.URL.createObjectURL=blob=>{context.downloads.push({blob});return 'blob:planilha';};dom.window.URL.revokeObjectURL=()=>{};
 dom.window.HTMLAnchorElement.prototype.click=function(){context.downloads.at(-1).name=this.download;context.downloads.at(-1).href=this.href;};
 context.openExcel=()=>{const d=context.document;if(!d.querySelector('[data-bar-menu-box=excel]'))d.querySelector('[data-bar-menu=excel]').click();return d.querySelector('[data-bar-menu-box=excel]');};
 context.download=async()=>{context.openExcel().querySelector('[data-excel-download]').click();const last=context.downloads.at(-1);return {...last,...readXlsx(new Uint8Array(await last.blob.arrayBuffer()))};};
 context.only=(key,labels)=>{const box=context.openExcel();box.querySelector(`[data-excel-none="${key}"]`).click();for(const label of labels)context.change([...box.querySelectorAll(`[data-excel-option="${key}"]`)].find(i=>i.closest('label').textContent.trim()===label),true);};
 return context;
}

test('M-41: Excel menu opens all checked, and the whole list comes as a real .xlsx with the ten columns',async()=>{
 const {dom,document:d,openExcel,download,only,change}=await excelPage();
 const box=openExcel();
 assert.equal(box.querySelector('.catalog-bar-menu-title').textContent,'Baixar em Excel');
 assert.equal(box.querySelector('[data-excel-selected]').checked,false);assert.match(box.querySelector('[data-excel-selected]').closest('label').textContent,/Só os itens selecionados \(0\)/);
 assert.match(box.textContent,/Ou escolha o que baixar:/);assert.match(box.textContent,/Tudo marcado = lista inteira/);
 assert.deepEqual([...box.querySelectorAll('.catalog-bar-column > strong')].map(s=>s.textContent),['Categoria','Tag','Estoque']);
 assert.deepEqual([...box.querySelectorAll('[data-excel-column=tag] label')].map(l=>l.textContent.trim()),['.cd','.ci','.pi','.ra','.sa','.sp','Sem tag']);
 assert.deepEqual([...box.querySelectorAll('[data-excel-column=category] label')].map(l=>l.textContent.trim()),['Acessórios','Celular','Celular Kit','Eletro','Eletro Kit','Insumos','Mala','Mala Kit','Sem categoria']);
 assert.deepEqual([...box.querySelectorAll('[data-excel-column=stock] label')].map(l=>l.textContent.trim()),['Negativo','Positivo','Zerado']);
 assert.ok([...box.querySelectorAll('[data-excel-option]')].every(i=>i.checked),'tudo marcado ao abrir');
 assert.equal(box.querySelector('[data-excel-download]').classList.contains('catalog-bar-primary'),true,'Baixar azul');
 // A escolha não depende dos filtros da tela: com Situação = Ativo na tela, o inativo vem igual.
 onlyThese(dom,d,'situation',['Ativo']);
 assert.ok(!listed(d).includes('dg019.ci'));
 const file=await download();
 assert.match(file.name,/^produtos-\d{4}-\d{2}-\d{2}\.xlsx$/);
 assert.equal(file.blob.type,'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet');
 assert.match(file.files['xl/workbook.xml'],/<sheet name="Produtos"/);
 // Título limpo (30/11/2026): entram Cor e Condição (depois da Descrição) e "Nome no Bling" (no fim).
 // Aqui o DaVinci não responde: Cor e Condição vazias e a Descrição com o nome inteiro (nada é tirado).
 assert.deepEqual(file.rows[0],['Código','Descrição','Cor','Condição','Categoria','Tag','Prioridade','Situação','Preço','Estoque','Nome no Bling','Produto modelo','Modelo do certificado','Modelo China','Cor China']);
 assert.deepEqual(file.rows.slice(1).map(r=>r[0]),['dg019.ra','dg019.sp','dg019.ci','dg019.ra+a001.ra','dg108.ra','dg020.sp','a001.sp','z2819','x.serv'],'lista inteira, sem o excluído');
 assert.deepEqual(file.rows[1],['dg019.ra',p2Name,null,null,'Celular','.ra',null,'Ativo',800,95,p2Name]);
 assert.deepEqual(file.rows[3],['dg019.ci','Uranyx F105 CI',null,null,'Celular','.ci',null,'Inativo',1,2,'Uranyx F105 CI']);
 assert.deepEqual(file.rows[8],['z2819','Sem tag',null,null,null,null,null,'Ativo',null,0,'Sem tag'],'sem categoria, sem tag, sem preço');
 assert.deepEqual(file.rows[9],['x.serv','Conserto',null,null,null,null,null,'Ativo',40,null,'Conserto'],'serviço: Estoque vazio, como o — da lista');
 assert.match(file.files['xl/worksheets/sheet1.xml'],/<c r="I2" s="2"><v>800<\/v><\/c>/,'o formato de dinheiro continua na coluna Preço (agora a I, depois da Prioridade)');
 assert.equal(d.querySelector('[data-bar-menu-box=excel]'),null,'Baixar fecha o menu');
 // Reabre sempre com tudo marcado e a caixa dos selecionados desmarcada.
 only('tag',['.sp']);change(openExcel().querySelector('[data-excel-selected]'),true);
 assert.ok(openExcel().querySelector('.catalog-bar-columns').classList.contains('is-off'),'com "Só os selecionados", as colunas ficam apagadas');
 d.body.click();assert.equal(d.querySelector('[data-bar-menu-box=excel]'),null,'clique fora fecha');
 const box2=openExcel();
 assert.ok([...box2.querySelectorAll('[data-excel-option]')].every(i=>i.checked)&&!box2.querySelector('[data-excel-selected]').checked,'reabre com tudo marcado');
});

test('M-41: Excel crosses Categoria + Tag + Estoque, and "Só os itens selecionados" ignores the columns',async()=>{
 const {document:d,download,only,pick,change,openExcel,downloads}=await excelPage();
 only('category',['Celular']);only('tag',['.sp']);only('stock',['Positivo']);
 let file=await download();
 assert.deepEqual(file.rows.slice(1),[['dg019.sp','Uranyx F105 SP',null,null,'Celular','.sp',null,'Ativo',560,57,'Uranyx F105 SP']],'só celulares .sp com estoque positivo');
 // Dentro da coluna, qualquer opção marcada.
 only('category',['Celular','Mala']);only('tag',['.sp']);only('stock',['Positivo']);
 file=await download();assert.deepEqual(file.rows.slice(1).map(r=>r[0]),['dg019.sp','a001.sp']);
 only('category',['Sem categoria']);file=await download();assert.deepEqual(file.rows.slice(1).map(r=>r[0]),['z2819','x.serv']);
 // Selecionados: dois marcados na lista, mesmo que as colunas não os pegassem.
 pick('dg108.ra');pick('z2819');
 only('tag',['.cd']);change(openExcel().querySelector('[data-excel-selected]'),true);only('tag',['.cd']);
 assert.match(openExcel().querySelector('[data-excel-selected]').closest('label').textContent,/\(2\)/);
 file=await download();assert.deepEqual(file.rows.slice(1).map(r=>r[0]),['dg108.ra','z2819']);
 // Nada atende: avisa e não baixa.
 const files=downloads.length;only('tag',[]);openExcel().querySelector('[data-excel-download]').click();
 assert.match(d.getElementById('notice').textContent,/Nenhum produto atende/);assert.equal(downloads.length,files);
});

// M-113…M-116 (27/11/2026): a lista do Produtos 2 nos exemplos dos pedidos — Custo no lugar do Preço,
// a coluna Cor, o Layout ▾ que escolhe as colunas e os filtros por coluna dentro dele. Um DaVinci de
// mentira responde a lista inteira numa chamada só (POST /api/produto-regras/lista) e o cadastro (GET/PUT
// de um produto), guardando a cor pela base (dg115.ci = dg115.sp = dg115). Cores de mentira só aqui:
// nada vai a banco nenhum (o fetch é o do teste).
const lp=(sku,name,extra={})=>({sku,name,kind:'simple',components:[],balances:[{depot:'geral',physical:'5',reserved:'0',available:'5'}],price:'1.0000',cost_price:null,details:{version:1,status:'active'},...extra});
const lineDg115={department:'Celular',pricing_id:'L115',model:'USM003',certificate_number:'07197-26-18234'};
const listRows=()=>[
 lp('dg115.ci','Uranyx A17 Pro Max 12.128 - Vermelho',{position:7,cost_price:'630.0000',price_table:{...lineDg115}}),
 lp('dg115.sp','Uranyx A17 Pro Max 12.128 - Vermelho (SP)',{position:6,cost_price:'630.0000',price_table:{...lineDg115}}),
 lp('dg054.sp+a004.sp+a019.sp','Uranyx A17 Branco + Relógio + Tag',{kind:'kit',position:5,cost_price:'717.0000',components:[{sku:'dg054.sp',quantity:'1'},{sku:'a004.sp',quantity:'1'},{sku:'a019.sp',quantity:'1'}],balances:[{depot:'geral',physical:'3',reserved:null,available:'3'}],category:{id:'k2'}}),
 lp('a001.sp','Mala Uranyx P',{position:4,cost_price:'95.5000',category:{id:'k3'},price_table:{department:'Mala',pricing_id:'L001'}}),
 lp('z2819','Peça sem tag',{position:3}),
 lp('x.serv','Conserto',{kind:'service',position:2,balances:[]}),
 lp('e.del.sp','Excluído',{position:8,details:{version:3,status:'deleted'}}),
];
const listCategories=[{id:'k2',name:'Celular Kit',path:'Celular Kit',status:'active'},{id:'k3',name:'Mala',path:'Mala',status:'active'}];
const listOrder=['dg115.ci','dg115.sp','dg054.sp+a004.sp+a019.sp','a001.sp','z2819','x.serv'];
function listDavinci(){
 const cores={'C-AZ':'Azul','C-VE':'Vermelho'},cor={'dg054+a004+a019':'C-AZ'};
 const base=sku=>String(sku).split('+').map(p=>p.replace(/\.(cd|ci|pi|ra|sa|sp)$/,'')).join('+');
 const none={condicao_ids:[],condicao_nomes:[],margem_min:null,margem_min_herdada:null,centro_custo:null,centro_custo_herdado:null,tem_linha:false,categoria_venda:null,categoria_venda_ativa:null,categoria_venda_origem:null,modelo:null,modelo_origem:null,certificado:null,certificado_numero:null,certificado_validade:null,condicao_resumo:'—',condicao_vigente:false,condicao_piso:null,fotos_count:null,videos_count:null,foto:false,embalagem:false,embalagens_count:null,
  // M-228/M-229: o que a /lista devolve para as colunas novas (Composição, Garantia, DUIMP e o Anúncio).
  composicao:null,produto_modelo:null,garantia_meses:null,duimp_tem:false,comprimento_anuncio_cm:null,largura_anuncio_cm:null,altura_anuncio_cm:null,peso_anuncio_kg:null};
 // M-127: o kit com Avulso e Salvado, a a001 com Novo. M-128: dg115 com 3 fotos e 4 vídeos; a001 só
 // com 2 vídeos e 2 arquivos de embalagem.
 const fixed={
  // M-142/M-143: como o servidor devolve (o modelo e o número da certificação; a categoria da linha).
  // M-229: dg115 com garantia de 12 meses e DUIMP; o kit com a Kit 7; a a001 Isento e garantia 0.
  dg115:{...none,margem_min_herdada:0.18,centro_custo_herdado:'Celular',tem_linha:true,categoria_venda:'Regular',categoria_venda_ativa:true,categoria_venda_origem:'linha',modelo:'USM003',modelo_origem:'certificado',certificado:'Anatel',certificado_numero:'07197-26-18234',certificado_validade:'30/07/2028',fotos_count:3,videos_count:4,foto:true,garantia_meses:12,duimp_tem:true},
  'dg054+a004+a019':{...none,condicao_ids:['K-AV','K-SA'],condicao_nomes:['Avulso','Salvado'],margem_min:0.2,margem_min_herdada:0.15,centro_custo:'Mala',centro_custo_herdado:'Celular',condicao_resumo:'até 30/11 · piso 5%',condicao_vigente:true,condicao_piso:0.05,composicao:'Kit 7'},
  a001:{...none,condicao_ids:['K-NO'],condicao_nomes:['Novo'],margem_min_herdada:0.125,centro_custo_herdado:'Mala',tem_linha:true,categoria_venda:'Queima',categoria_venda_ativa:false,categoria_venda_origem:'linha',condicao_resumo:'01/12 a 05/12 · sem piso',condicao_vigente:true,fotos_count:0,videos_count:2,embalagem:true,embalagens_count:2,certificado:'Isento',garantia_meses:0},
 };
 const row=sku=>{const b=base(sku);return {sku_base:b,cor_id:cor[b]||null,cor:cores[cor[b]]||null,...(fixed[b]||none)};};
 const fake={cor,lists:[],puts:[],listStatus:200,routes:{
  '/api/produto-regras/lista':body=>{fake.lists.push(body);if(fake.listStatus!==200)return {status:fake.listStatus,body:{detail:{code:'sem_permissao',message:'Sem permissão.'}}};const ignored=body.produtos.filter(i=>i.sku==='z2819');return {body:{produtos:Object.fromEntries(body.produtos.filter(i=>!ignored.includes(i)).map(i=>[i.sku,row(i.sku)])),ignorados:ignored.map(i=>i.sku),pode_editar:true}};},
  '/api/produto-regras/*':(body,call)=>{
   const sku=decodeURIComponent(call.path.slice('/api/produto-regras/'.length)),b=base(sku);
   if(call.method==='PUT'){fake.puts.push([sku,body]);if(body.cor_id)cor[b]=body.cor_id;else delete cor[b];}
   return {body:regrasDg115({sku,sku_base:b,cor_id:cor[b]||null,cor:cores[cor[b]]||null})};
  },
  '/api/produto-cadastros/cores':{body:{cores:Object.entries(cores).map(([id,nome])=>({id,nome}))}},
  '/api/pricing/*':{status:404,body:{}},
  '/api/erp-local/stock-movements':(_,c)=>({body:{...p2Moves,sku:new URL(c.url,'http://x').searchParams.get('sku')}}),
 }};
 return fake;
}
async function listPage(options={}){
 const fake=listDavinci();
 const page=await p2Page({products:listRows(),categories:listCategories,...options,routes:{...fake.routes,...(options.routes||{})}});
 await tick(8);
 const d=page.document,heads=()=>[...d.querySelectorAll('.product-list table.p2-list thead th')];
 Object.assign(page,{fake,
  heads:()=>heads().map(th=>th.textContent.trim()),
  cell:(sku,key)=>{const i=heads().findIndex(th=>th.dataset.column===key),row=d.querySelector(`[data-product-select="${sku}"]`)?.closest('tr');return i<0||!row?undefined:row.children[i];},
  layout:()=>{if(!d.querySelector('[data-bar-menu-box=layout]'))d.querySelector('[data-bar-menu=layout]').click();return d.querySelector('[data-bar-menu-box=layout]');},
 });
 page.text=(sku,key)=>page.cell(sku,key)?.textContent;
 page.column=(key,on)=>page.change(page.layout().querySelector(`[data-layout-column="${key}"]`),on);
 page.link=key=>page.layout().querySelector(`[data-layout-filter="${key}"]`);
 page.filter=key=>{if(!page.layout().querySelector(`[data-layout-filter-box="${key}"]`))page.link(key).click();return d.querySelector(`[data-layout-filter-box="${key}"]`);};
 page.values=key=>[...page.filter(key).querySelectorAll('[data-layout-value]')].map(i=>[i.closest('label').textContent,i.checked]);
 page.only=(key,labels)=>{page.filter(key).querySelector(`[data-layout-filter-none="${key}"]`).click();for(const l of labels){const i=[...page.filter(key).querySelectorAll('[data-layout-value]')].find(i=>i.closest('label').textContent===l);assert.ok(i,`opção ${l}`);page.change(i,true);}};
 page.all=key=>page.filter(key).querySelector(`[data-layout-filter-all="${key}"]`).click();
 page.number=(key,value)=>page.change(page.filter(key).querySelector(`[data-layout-number="${key}"]`),value);
 page.pager=()=>d.querySelector('.product-list .reference-pager span').textContent;
 return page;
}

test('M-113: Custo in place of Preço — cost_price with comma and two places, "—" without; the Estoque number still opens the stock',async()=>{
 const e=await listPage(),d=e.document;
 assert.deepEqual(e.heads(),['','Descrição','Condição','Produto modelo','Cor','Código','Modelo do certificado','Custo','Estoque']);
 assert.equal(e.text('dg115.ci','cost'),'630,00','dg115.ci: 630,00 (o price 1,00 não aparece)');
 assert.equal(e.text('dg054.sp+a004.sp+a019.sp','cost'),'717,00');
 assert.equal(e.text('a001.sp','cost'),'95,50');
 assert.equal(e.text('z2819','cost'),'—','sem custo: como o Preço sem preço');
 assert.doesNotMatch(d.querySelector('.product-list table.p2-list').textContent,/Preço|1,00/);
 // Estoque: o mesmo botão (só a letra mudou, no CSS) e o clique abre o estoque à direita.
 const stock=e.cell('dg115.ci','stock').querySelector('button.p2-stock');
 assert.equal(stock.textContent,'5');stock.click();await tick(6);
 assert.deepEqual(e.called('/api/erp-local/stock-movements').map(c=>c.url),['/api/erp-local/stock-movements?sku=dg115.ci&depot=']);
 assert.ok(e.cell('dg115.ci','stock').classList.contains('is-open'));
 assert.equal(e.text('x.serv','stock'),'—','serviço continua sem número');
 // O rodapé de páginas desta lista leva a classe das letras novas (as outras telas ficam como eram).
 assert.ok(d.querySelector('.product-list .reference-pager').classList.contains('p2-pager'));
 assert.equal(e.pager(),'1–6 de 6');
 d.querySelector('[data-products-view=listings]').click();await tick(6);
 assert.equal(d.querySelector('.p2-pager'),null);
});

test('M-114: Cor right after Descrição — all products in one call, by the code without the tag; Vermelho chosen in dg115.ci shows on dg115.ci and dg115.sp',async()=>{
 const e=await listPage(),d=e.document;
 // Uma chamada só para a lista inteira (sem o excluído), com a linha e a categoria de cada um.
 assert.equal(e.fake.lists.length,1);
 const call=e.called('/api/produto-regras/lista')[0];
 assert.equal(call.method,'POST');assert.equal(call.credentials,'same-origin');
 assert.deepEqual(call.body,{produtos:[
  {sku:'dg115.ci',linha:'L115'},{sku:'dg115.sp',linha:'L115'},{sku:'dg054.sp+a004.sp+a019.sp',categoria:'Celular Kit'},
  {sku:'a001.sp',linha:'L001',categoria:'Mala'},{sku:'z2819'},{sku:'x.serv'}]});
 assert.equal(e.calls.filter(c=>c.path.startsWith('/api/produto-regras/')&&c.path!=='/api/produto-regras/lista').length,0,'nenhuma chamada por produto');
 // M-200: a Condição entrou antes da Cor (logo depois da Descrição). M-212: entre as duas, a Produto modelo.
 assert.deepEqual(e.heads().slice(0,6),['','Descrição','Condição','Produto modelo','Cor','Código']);
 assert.equal(d.querySelector('.product-list col:nth-child(3)').className,'p2-col-condicao');
 assert.equal(d.querySelector('.product-list col:nth-child(4)').className,'p2-col-produto_modelo');
 assert.equal(d.querySelector('.product-list col:nth-child(5)').className,'p2-col-cor');
 assert.equal(e.text('dg054.sp+a004.sp+a019.sp','cor'),'Azul');
 assert.equal(e.text('dg115.ci','cor'),'—','M-363: sem cor, "—"');assert.equal(e.text('z2819','cor'),'—','ignorado pelo DaVinci: "—"');
 assert.equal(e.cell('dg054.sp+a004.sp+a019.sp','cor').querySelector('button,a,input,select'),null,'só o texto: nada para clicar');
 // O teste do pedido: escolher Vermelho no cadastro do dg115.ci e voltar à lista.
 d.querySelector('[data-edit-product="dg115.ci"]').click();await tick(8);
 d.querySelector('[data-campo=cor] [data-p2-menu]').click();await tick(8);
 [...d.querySelectorAll('[data-campo=cor] [data-p2-menu-opcao]')].find(i=>i.closest('label').textContent==='Vermelho').click();await tick(10);
 assert.deepEqual(e.fake.puts,[['dg115.ci',{cor_id:'C-VE'}]]);
 d.getElementById('product-edit-cancel').click();await tick(8);
 assert.equal(e.fake.lists.length,2,'voltou do cadastro que trocou a cor: a lista relê as colunas');
 assert.equal(e.text('dg115.ci','cor'),'Vermelho');assert.equal(e.text('dg115.sp','cor'),'Vermelho','a mesma cor: o DaVinci guarda pelo código sem a tag');
 assert.equal(e.text('a001.sp','cor'),'—');
 // Abrir e voltar sem trocar nada não relê; Atualizar relê.
 d.querySelector('[data-edit-product="a001.sp"]').click();await tick(8);d.getElementById('product-edit-cancel').click();await tick(8);
 assert.equal(e.fake.lists.length,2);
 e.fake.cor['dg115']='C-AZ';
 d.querySelector('#catalog-search [data-products-refresh]').click();await tick(10);
 assert.equal(e.fake.lists.length,3);assert.equal(e.text('dg115.sp','cor'),'Azul','Atualizar já mostra a cor nova');
});

test('M-114/M-115: without the DaVinci (or without permission) the DaVinci columns stay empty and the rest of the list is the same',async()=>{
 for(const status of [403,503]){
  const fake=listDavinci();fake.listStatus=status;
  const e=await listPage({routes:fake.routes}),d=e.document;
  e.layout().querySelector('[data-layout-all]').click();
  assert.deepEqual(listed(d),listOrder);
  for(const key of ['cor','sale_category','cost_center','condicao','special','photo','packaging'])assert.equal(e.text('dg115.ci',key),'—',`${status}: ${key} vazio (M-363: "—")`);
  assert.equal(d.querySelector('.product-list tbody .p2-list-midia'),null,'sem selo');
  assert.deepEqual(['code','model','number','category','cost','stock'].map(k=>e.text('dg115.ci',k)),['dg115.ci','USM003','07197-26-18234','Sem categoria','630,00','5']);
  assert.doesNotMatch(d.getElementById('notice').textContent||'',/permiss/i,'sem aviso: só as células vazias');
 }
});

test('M-115: Layout right before Excel — one box per column in the table order, Condição/Cor/Código/Custo/Estoque at first, remembered in this browser',async()=>{
 const e=await listPage(),d=e.document,w=e.dom.window;
 const bar=d.querySelector('#catalog-search');
 assert.deepEqual([...bar.querySelectorAll(':scope > .catalog-bar-filter > button')].map(b=>b.textContent.trim()),['Estoque','Tags','Categoria','Situação','Layout','Excel','Configuração','Incluir']);
 const button=bar.querySelector('[data-bar-menu=layout]');
 assert.ok(button.classList.contains('catalog-bar-button'));assert.equal(button.querySelectorAll('svg').length,1,'o nome e a setinha');
 assert.equal(button.getAttribute('aria-expanded'),'false');
 const box=e.layout();
 assert.ok(box.classList.contains('catalog-bar-menu'));assert.equal(d.querySelector('[data-bar-menu=layout]').getAttribute('aria-expanded'),'true');
 assert.deepEqual([...box.querySelectorAll(':scope > .catalog-bar-menu-head button')].map(b=>b.textContent),['Marcar todas','Limpar']);
 const options=()=>[...e.layout().querySelectorAll('[data-layout-column]')].map(i=>[i.closest('label').textContent,i.checked]);
 // M-200: "Condição" é a 1ª caixa (antes de "Cor" e "Código (SKU)") e vem marcada; as demais como antes.
 // M-212: "Produto modelo" (marcada) logo antes de "Cor"; "Modelo" virou "Modelo do certificado".
 // M-229: depois de Estoque, em A–Z e desmarcadas, Certificado, Composição, Dimensões, DUIMP, Formato e Garantia.
 assert.deepEqual(options(),[['Condição',true],['Produto modelo',true],['Cor',true],['Código (SKU)',true],['Modelo do certificado',true],['Número',false],['Categoria',false],['Categoria de venda',false],['Prioridade',false],['Centro de custo',false],['Condição de venda',false],['Custo',true],['Fotos',false],['Embalagem',false],['Estoque',true],['Certificado',false],['Composição',false],['Dimensões',false],['DUIMP',false],['Formato',false],['Garantia',false]]);
 // O teste do pedido: marcar Modelo e Número (Modelo já vem marcada desde 30/11/2026: entrou no padrão).
 assert.deepEqual(e.heads(),['','Descrição','Condição','Produto modelo','Cor','Código','Modelo do certificado','Custo','Estoque']);
 e.column('model',true);e.column('number',true);
 assert.ok(d.querySelector('[data-bar-menu-box=layout]'),'o menu continua aberto');
 assert.deepEqual(e.heads(),['','Descrição','Condição','Produto modelo','Cor','Código','Modelo do certificado','Número','Custo','Estoque']);
 assert.equal(e.text('dg115.ci','model'),'USM003');assert.equal(e.text('dg115.ci','number'),'07197-26-18234');
 assert.equal(e.text('a001.sp','model'),'—','M-212: sem modelo do certificado, "—"');
 const table=()=>d.querySelector('.product-list table.p2-list');
 assert.equal(table().style.minWidth,`${32+280+110+130+90+130+156+130+110+110}px`,'a Descrição nunca com menos de 280px');
 assert.ok(d.querySelector('.p2-frame.p2-list-frame > table.p2-list'),'rola para o lado dentro da moldura');
 // Todas: cada coluna com o dado do cadastro, centralizada como o Código, em uma linha e sem clique.
 e.layout().querySelector('[data-layout-all]').click();
 // M-127: Condição no lugar da Margem mínima; "Foto" virou "Fotos". M-200: a Condição é a 1ª.
 // M-229: as seis novas no fim, nessa ordem.
 assert.deepEqual(e.heads(),['','Descrição','Condição','Produto modelo','Cor','Código','Modelo do certificado','Número','Categoria','Categoria de venda','Prioridade','Centro de custo','Condição de venda','Custo','Fotos','Embalagem','Estoque','Certificado','Composição','Dimensões','DUIMP','Formato','Garantia']);
 assert.deepEqual([...d.querySelectorAll('.product-list col')].map(c=>c.className).slice(2),['condicao','produto_modelo','cor','code','model','number','category','sale_category','prioridade','cost_center','special','cost','photo','packaging','stock','certificado','composicao','dimensoes','duimp','formato','garantia'].map(k=>'p2-col-'+k));
 const rowOf=sku=>cellsOf(d.querySelector(`[data-product-select="${sku}"]`).closest('tr')).slice(2);
 // M-128: Fotos e Embalagem com a contagem (fora da moldura, sem clique) ou "—".
 // M-212: Produto modelo e Modelo do certificado com "—" quando vazios.
 // M-229: Certificado (o tipo), Composição, Dimensões (a Real; aqui nenhuma), DUIMP, Formato e Garantia.
 // M-363: sem a Tag de envio; vazio, em toda coluna: "—".
 assert.deepEqual(rowOf('dg115.ci'),['—','—','—','dg115.ci','USM003','07197-26-18234','Sem categoria','Regular','—','Celular','—','630,00','3 fotos','—','5','Anatel','—','—','Sim','Simples','12 meses'],'dg115.ci como no pedido');
 assert.deepEqual(rowOf('dg054.sp+a004.sp+a019.sp'),['Avulso, Salvado','—','Azul','dg054.sp+a004.sp+a019.sp','—','—','Celular Kit','—','—','Mala','até 30/11 · piso 5%','717,00','—','—','3','—','Kit 7','—','Não','Composto','—']);
 assert.deepEqual(rowOf('a001.sp'),['Novo','—','—','a001.sp','—','—','Mala','Queima (inativa)','—','Mala','01/12 a 05/12 · sem piso','95,50','2 vídeos','2 arquivos','5','Isento','—','—','Não','Simples','—'],'garantia 0: "—"');
 assert.deepEqual(rowOf('x.serv'),['—','—','—','x.serv','—','—','Sem categoria','—','—','—','—','—','—','—','—','—','—','—','Não','—','—'],'serviço: Formato "—"');
 assert.deepEqual(rowOf('z2819').slice(15),['—','—','—','—','Simples','—'],'M-229: sem resposta do DaVinci, "—" (menos Dimensões, a Real, e Formato)');
 assert.ok([...d.querySelectorAll('.product-list thead th')].slice(2).every(th=>th.classList.contains('p2-num')));
 assert.ok([...d.querySelectorAll('.product-list tbody td')].filter((td,i)=>i%23>1).every(td=>td.classList.contains('p2-num')),'todas centralizadas como o Código');
 assert.equal(d.querySelectorAll('.product-list tbody button:not(.p2-name):not(.p2-stock),.product-list tbody a').length,0,'fora da moldura, só o nome e o Estoque abrem algo');
 // As larguras do pedido: Condição 110 (M-127; a 1ª desde a M-200), Cor 90, Código 130, Modelo 130 (era 90
 // até 30/11/2026: o modelo nosso da mala, "Brilho Listrada P1", não cabia), Número 130, Categoria 120,
 // Categoria de venda 140, Centro 110 (a Tag, 90, saiu na M-363), Condição de venda 170, Custo 110, Fotos 90 e Embalagem 100
 // (M-128), Estoque 110. M-212: Produto modelo 130 (a largura que a Modelo tinha) e Modelo do certificado 156.
 // M-229: Certificado 110, Composição 110, Dimensões 190, DUIMP 80, Formato 100 e Garantia 100.
 assert.equal(table().style.minWidth,`${32+280+[110,130,90,130,156,130,120,140,84,110,170,110,90,100,110,110,110,190,80,100,100].reduce((a,b)=>a+b,0)}px`);
 // Limpar: só a seleção e a Descrição ficam.
 e.layout().querySelector('[data-layout-none]').click();
 assert.deepEqual(e.heads(),['','Descrição']);assert.equal(table().style.minWidth,'312px');
 assert.equal(cellsOf(d.querySelector('[data-product-select="dg115.ci"]').closest('tr')).length,2);
 // Guardado no navegador; recarregar a página volta igual.
 e.column('cor',true);e.column('special',true);e.column('stock',true);
 const saved=w.localStorage.getItem('erp.produtos2.colunas');
 assert.deepEqual(JSON.parse(saved),Object.fromEntries(['condicao','produto_modelo','cor','code','model','number','category','sale_category','prioridade','cost_center','special','cost','photo','packaging','stock','certificado','composicao','dimensoes','duimp','formato','garantia'].map(k=>[k,['cor','special','stock'].includes(k)])));
 const again=await listPage({beforeOpen:win=>win.localStorage.setItem('erp.produtos2.colunas',saved)});
 // M-123: a escolha guardada pela chave (special) continua valendo, agora com o nome novo.
 assert.deepEqual(again.heads(),['','Descrição','Cor','Condição de venda','Estoque']);
 // Opção que não estava na escolha guardada segue o padrão; guardado estragado = padrão. M-212: a Produto
 // modelo, que não estava, também (ligada), com a Modelo guardada ligada ou desligada.
 const partial=await listPage({beforeOpen:win=>win.localStorage.setItem('erp.produtos2.colunas','{"cor":false,"model":true}')});
 assert.deepEqual(partial.heads(),['','Descrição','Condição','Produto modelo','Código','Modelo do certificado','Custo','Estoque']);
 const semModelo=await listPage({beforeOpen:win=>win.localStorage.setItem('erp.produtos2.colunas','{"cor":false,"model":false}')});
 assert.deepEqual(semModelo.heads(),['','Descrição','Condição','Produto modelo','Código','Custo','Estoque']);
 const broken=await listPage({beforeOpen:win=>win.localStorage.setItem('erp.produtos2.colunas','{x')});
 assert.deepEqual(broken.heads(),['','Descrição','Condição','Produto modelo','Cor','Código','Modelo do certificado','Custo','Estoque']);
 // M-200: a escolha guardada ANTES (as 14 chaves, Condição e Modelo desligados, a ordem antiga no texto) continua
 // valendo — a Condição só aparece se a pessoa ligar — e a ordem é sempre a nova: ligada, ela vem logo
 // depois da Descrição, não importa a ordem em que as chaves foram guardadas.
 const antiga=JSON.stringify(Object.fromEntries(['cor','code','model','number','category','sale_category','tag','cost_center','condicao','special','cost','photo','packaging','stock'].map(k=>[k,['cor','code','cost','stock'].includes(k)])));
 const guardou=await listPage({beforeOpen:win=>win.localStorage.setItem('erp.produtos2.colunas',antiga)});
 // M-212: a Produto modelo não estava nessa escolha: vem pelo padrão (ligada), logo antes da Cor.
 assert.deepEqual(guardou.heads(),['','Descrição','Produto modelo','Cor','Código','Custo','Estoque'],'quem já guardou continua com a sua escolha');
 guardou.column('condicao',true);
 assert.deepEqual(guardou.heads(),['','Descrição','Condição','Produto modelo','Cor','Código','Custo','Estoque'],'ligada: logo depois da Descrição');
 assert.deepEqual(Object.keys(JSON.parse(guardou.dom.window.localStorage.getItem('erp.produtos2.colunas'))),['condicao','produto_modelo','cor','code','model','number','category','sale_category','prioridade','cost_center','special','cost','photo','packaging','stock','certificado','composicao','dimensoes','duimp','formato','garantia','tag'],'M-363: a escolha guardada da Tag de envio fica');
 const ligadaAntes=await listPage({beforeOpen:win=>win.localStorage.setItem('erp.produtos2.colunas',antiga.replace('"condicao":false','"condicao":true'))});
 assert.deepEqual(ligadaAntes.heads(),['','Descrição','Condição','Produto modelo','Cor','Código','Custo','Estoque'],'guardada ligada na ordem antiga: aparece na ordem nova');
 // Abrir e fechar a lista (e o menu Layout) sem mexer em nenhuma caixa não grava nada.
 const nada=await listPage();nada.layout();nada.document.body.click();
 assert.equal(nada.dom.window.localStorage.getItem('erp.produtos2.colunas'),null,'nada guardado sem mexer no Layout');
 // Fecha como os menus da barra: clique fora e ESC.
 again.layout();again.document.body.click();assert.equal(again.document.querySelector('[data-bar-menu-box=layout]'),null);
 again.layout();again.document.dispatchEvent(new again.dom.window.KeyboardEvent('keydown',{key:'Escape',bubbles:true}));assert.equal(again.document.querySelector('[data-bar-menu-box=layout]'),null);
 // Um menu aberto por vez: abrir o Excel fecha o Layout.
 again.layout();again.document.querySelector('[data-bar-menu=excel]').click();
 assert.equal(again.document.querySelector('[data-bar-menu-box=layout]'),null);assert.ok(again.document.querySelector('[data-bar-menu-box=excel]'));
});

// M-127 (28/11/2026): o filtro da Margem mínima saiu com a coluna; a Condição ganhou o dela.
test('M-116: Filtrar in the Layout menu — Cor Azul keeps the kit (M-363: the Tag filter left the Layout), Condição de venda 6 hides it, and off brings the whole list back',async()=>{
 const e=await listPage(),d=e.document,w=e.dom.window;
 const box=e.layout();
 // M-200: o "Filtrar" da Condição vai junto com ela, na 1ª linha (a ordem da tela, não A–Z).
 // M-229: Produto modelo ganha o dele; as seis colunas novas também têm, depois de Estoque.
 assert.deepEqual([...box.querySelectorAll('[data-layout-filter]')].map(b=>[b.closest('[data-layout-row]').dataset.layoutRow,b.textContent]),[['condicao','Filtrar'],['produto_modelo','Filtrar'],['cor','Filtrar'],['category','Filtrar'],['sale_category','Filtrar'],['prioridade','Filtrar'],['cost_center','Filtrar'],['special','Filtrar'],['cost','Filtrar'],['photo','Filtrar'],['packaging','Filtrar'],['stock','Filtrar'],['certificado','Filtrar'],['composicao','Filtrar'],['dimensoes','Filtrar'],['duimp','Filtrar'],['formato','Filtrar'],['garantia','Filtrar']],'M-138…M-140: Custo, Fotos, Embalagem e Estoque também, na ordem das linhas');
 assert.ok([...box.querySelectorAll('[data-layout-filter]')].every(b=>b.classList.contains('p2-layout-link')&&b.closest('.p2-layout-row').querySelector('label')));
 // Abre logo abaixo da opção; de novo, recolhe.
 const kit='dg054.sp+a004.sp+a019.sp',cor=e.filter('cor');e.column('cor',false);
 assert.equal(cor.previousElementSibling.dataset.layoutRow,'cor');assert.equal(e.link('cor').getAttribute('aria-expanded'),'true');
 assert.deepEqual([...cor.querySelectorAll('.catalog-bar-menu-head button')].map(b=>b.textContent),['Marcar todas','Limpar']);
 assert.deepEqual(e.values('cor'),[['Azul',true],['(em branco)',true]],'os textos da coluna, sem repetir, em ordem alfabética, tudo marcado');
 e.link('cor').click();assert.equal(e.layout().querySelector('[data-layout-filter-box=cor]'),null);assert.equal(e.link('cor').getAttribute('aria-expanded'),'false');
 // O teste do pedido (era a Tag .ci; M-363).
 e.only('cor',['Azul']);
 assert.deepEqual(listed(d),[kit]);assert.equal(e.pager(),'1–1 de 1');assert.equal(barCount(d),'1 produto · 0 selecionados');
 assert.equal(e.link('cor').textContent,'Filtro ligado');assert.ok(e.link('cor').classList.contains('is-on'));
 assert.ok(d.querySelector('[data-bar-menu=layout]').classList.contains('is-filtered'),'Layout destacado com filtro ligado');
 assert.equal(e.heads().includes('Cor'),false,'filtra pela coluna mesmo com ela desligada na tabela');
 assert.equal(e.layout().querySelector('[data-layout-filter=min_margin],[data-layout-filter-box=min_margin],[data-layout-margin-op],[data-layout-number=min_margin]'),null,'sem o filtro da Margem mínima');
 // Digitando: vale 250 ms depois da última tecla, e o cursor fica no campo.
 const typed=e.filter('special').querySelector('[data-layout-number=special]');typed.value='6';typed.dispatchEvent(new w.Event('input',{bubbles:true}));
 await new Promise(r=>setTimeout(r,300));
 assert.deepEqual(listed(d),[],'o piso do kit é 5%');assert.equal(d.activeElement?.dataset.layoutNumber,'special');
 assert.equal(e.link('special').textContent,'Filtro ligado');assert.equal(e.pager(),'0–0 de 0');
 e.number('special','');assert.deepEqual(listed(d),[kit]);assert.equal(e.link('special').textContent,'Filtrar');
 e.number('special','6');assert.deepEqual(listed(d),[]);
 assert.deepEqual([...e.filter('special').querySelectorAll('span')].map(s=>s.textContent),['margem a partir de','%']);
 // M-123: o filtro dessa opção funciona igual, com o nome novo.
 assert.equal(e.filter('special').getAttribute('aria-label'),'Filtrar Condição de venda');
 assert.equal(e.filter('special').querySelector('[data-layout-number=special]').getAttribute('aria-label'),'Condição de venda em %');
 assert.equal(e.link('special').getAttribute('aria-label'),'Filtro ligado: Condição de venda');
 assert.doesNotMatch(e.layout().textContent,/Condição especial/);
 // Desligar: a lista volta inteira e o Layout sem destaque.
 e.number('special','');e.all('cor');
 assert.deepEqual(listed(d),listOrder);assert.equal(e.pager(),'1–6 de 6');
 assert.ok(!d.querySelector('[data-bar-menu=layout]').classList.contains('is-filtered'));
 assert.deepEqual([...e.layout().querySelectorAll('[data-layout-filter]')].map(b=>b.textContent),Array(18).fill('Filtrar'));
});

test('M-116: each filter by the rules — boxes with "(em branco)", the Condição de venda floor, with the search and the bar',async()=>{
 const e=await listPage(),d=e.document;
 assert.deepEqual(e.values('cor'),[['Azul',true],['(em branco)',true]]);
 e.only('cor',['(em branco)']);assert.deepEqual(listed(d),['dg115.ci','dg115.sp','a001.sp','z2819','x.serv']);
 e.only('cor',['Azul']);assert.deepEqual(listed(d),['dg054.sp+a004.sp+a019.sp']);
 e.only('cor',[]);assert.deepEqual(listed(d),[],'nada marcado: nenhum produto');assert.equal(e.link('cor').textContent,'Filtro ligado');
 e.all('cor');assert.equal(e.link('cor').textContent,'Filtrar');
 assert.deepEqual(e.values('category'),[['Celular Kit',true],['Mala',true],['Sem categoria',true]]);
 e.only('category',['Sem categoria']);assert.deepEqual(listed(d),['dg115.ci','dg115.sp','z2819','x.serv']);e.all('category');
 assert.deepEqual(e.values('sale_category'),[['—',true],['Queima (inativa)',true],['Regular',true],['(em branco)',true]],'z2819, ignorado pelo DaVinci, tem a célula vazia');
 e.only('sale_category',['Regular']);assert.deepEqual(listed(d),['dg115.ci','dg115.sp']);e.all('sale_category');
 assert.deepEqual(e.values('cost_center'),[['—',true],['Celular',true],['Mala',true],['(em branco)',true]]);
 e.only('cost_center',['Mala']);assert.deepEqual(listed(d),['dg054.sp+a004.sp+a019.sp','a001.sp'],'o escolhido (kit) e o herdado (a001)');e.all('cost_center');
 // Condição de venda: vigente e com piso ≥ N ("sem piso" não tem número); aceita vírgula.
 e.number('special','5');assert.deepEqual(listed(d),['dg054.sp+a004.sp+a019.sp']);
 e.number('special','5,5');assert.deepEqual(listed(d),[]);
 e.number('special','0');assert.deepEqual(listed(d),['dg054.sp+a004.sp+a019.sp'],'a001 tem condição, mas sem piso');
 e.number('special','abc');assert.deepEqual(listed(d),listOrder,'não é número: sem filtro');assert.equal(e.link('special').textContent,'Filtrar');
 // Junto com a busca e os filtros da barra.
 e.number('special','');e.only('cost_center',['Celular','Mala']);
 assert.deepEqual(listed(d),['dg115.ci','dg115.sp','dg054.sp+a004.sp+a019.sp','a001.sp']);
 onlyThese(e.dom,d,'category',['Mala']);assert.deepEqual(listed(d),['a001.sp']);
 allOf(d,'category');
 const search=d.querySelector('#catalog-search [name=query]');search.value='Uranyx A17';e.submit(d.querySelector('#catalog-search'));
 assert.deepEqual(listed(d),['dg115.ci','dg115.sp','dg054.sp+a004.sp+a019.sp']);
});

test('M-116: the filters cover the whole list (back to page 1), stay on Atualizar and after the cadastro, are not saved, and the Excel ignores them as it ignores the bar',async()=>{
 const more=Array.from({length:130},(_,i)=>lp(`m${String(i).padStart(3,'0')}.ra`,`Mala ${i}`,{position:100+i,category:{id:'k3'}}));
 const e=await listPage({products:[...listRows(),...more]}),d=e.document,w=e.dom.window;
 assert.equal(e.pager(),'1–100 de 136');
 d.querySelector('[data-catalog-offset="100"]').click();assert.equal(e.pager(),'101–136 de 136');
 e.only('cost_center',['Celular','Mala']);
 assert.equal(e.pager(),'1–4 de 4','a lista inteira, de novo na primeira página');
 assert.deepEqual(listed(d),['dg115.ci','dg115.sp','dg054.sp+a004.sp+a019.sp','a001.sp']);
 // Atualizar e voltar do cadastro: continuam (como os da barra).
 d.querySelector('#catalog-search [data-products-refresh]').click();await tick(10);
 assert.equal(e.pager(),'1–4 de 4');
 d.querySelector('[data-edit-product="a001.sp"]').click();await tick(8);d.getElementById('product-edit-cancel').click();await tick(8);
 assert.equal(e.pager(),'1–4 de 4');
 assert.ok(d.querySelector('[data-bar-menu=layout]').classList.contains('is-filtered'));
 // Não vão para o navegador: só a escolha das colunas fica guardada.
 assert.equal(w.localStorage.getItem('erp.produtos2.colunas'),null,'nada guardado: ninguém mexeu nas colunas');
 e.column('cost_center',true);
 assert.deepEqual(Object.keys(JSON.parse(w.localStorage.getItem('erp.produtos2.colunas'))).length,21);
 assert.ok(Object.values(JSON.parse(w.localStorage.getItem('erp.produtos2.colunas'))).every(v=>typeof v==='boolean'));
 const reloaded=await listPage({products:[...listRows(),...more],beforeOpen:win=>win.localStorage.setItem('erp.produtos2.colunas',w.localStorage.getItem('erp.produtos2.colunas'))});
 assert.equal(reloaded.pager(),'1–100 de 136','recarregar zera os filtros');assert.ok(reloaded.heads().includes('Centro de custo'),'e mantém as colunas');
});

test('M-115/M-116: the Excel file is the same with any columns and ignores the Layout filters',async()=>{
 const e=await excelPage(),d=e.document,before=(await e.download()).rows;
 assert.deepEqual(before[0],['Código','Descrição','Cor','Condição','Categoria','Tag','Prioridade','Situação','Preço','Estoque','Nome no Bling','Produto modelo','Modelo do certificado','Modelo China','Cor China']);
 d.querySelector('[data-bar-menu=layout]').click();d.querySelector('[data-bar-menu-box=layout] [data-layout-all]').click();
 d.querySelector('[data-bar-menu-box=layout] [data-layout-filter=cor]').click();d.querySelector('[data-layout-filter-none=cor]').click();
 assert.deepEqual(listed(d),[],'nenhum produto na tela');
 const after=(await e.download()).rows;
 assert.deepEqual(after,before,'o arquivo não muda');
});

test('M-114…M-116: the list asks again only when what goes in the call changed; more than 20.000 products go in parts',async()=>{
 const e=await listPage(),d=e.document,w=e.dom.window;
 assert.equal(e.fake.lists.length,1);
 // Como o servidor de verdade: cada state relido é um objeto novo (o de cada minuto, no modo Consulta).
 const plain=w.fetch,snapshot=await (await plain('/api/erp-local/state')).json();
 w.fetch=async(url,options)=>String(url)==='/api/erp-local/state'?{ok:true,status:200,json:async()=>JSON.parse(JSON.stringify(snapshot))}:plain(url,options);
 d.getElementById('refresh').click();await tick(10);
 assert.equal(e.fake.lists.length,1,'o state de cada minuto igual: não relê');
 snapshot.products.push(lp('n001.sp','Produto novo',{position:50}));
 d.getElementById('refresh').click();await tick(10);
 assert.equal(e.fake.lists.length,2,'produto novo na lista: relê');assert.equal(e.fake.lists[1].produtos.at(-1).sku,'n001.sp');
 assert.equal(e.text('n001.sp','cor'),'—');
 snapshot.products.find(p=>p.sku==='a001.sp').category={id:'k2'};
 d.getElementById('refresh').click();await tick(10);
 assert.equal(e.fake.lists.length,3,'a categoria mudou (vai na chamada): relê');
 assert.deepEqual(e.fake.lists[2].produtos.find(i=>i.sku==='a001.sp'),{sku:'a001.sp',linha:'L001',categoria:'Celular Kit'});
 const big=Array.from({length:20001},(_,i)=>lp(`b${i}.sp`,`Produto ${i}`,{position:i}));
 const b=await listPage({products:big});
 assert.deepEqual(b.fake.lists.map(l=>l.produtos.length),[20000,1]);
 assert.equal(b.text('b20000.sp','cor'),'—');
});

// M-127/M-128 (28/11/2026): os exemplos dos pedidos, com a lista que o DaVinci devolve
// (condicao_nomes A–Z; fotos_count, videos_count e embalagens_count da linha da Tabela de Preços).
// Dentro da moldura (Produtos 2 no DaVinci) o selo abre a janela do cadastro; fora dela, só a contagem.
const M128_LINHA='7b0c2c1e-8f0e-4c55-9a51-2f0b8a3c1d15',M128_MALA='5d1a8c3e-2b4f-4e6a-9c7d-1f2e3a4b5c6d',M128_VIDEO='c3d4e5f6-0000-4000-8000-000000000004',M128_VAZIA='c3d4e5f6-0000-4000-8000-000000000003';
const m128Rows=()=>[
 lp('dg115.ci','Uranyx A17 Pro Max 12.128 - Vermelho',{position:9,details:{version:1,status:'active',condition:'Novo'},price_table:{department:'Celular',pricing_id:M128_LINHA}}),
 lp('dg115.sp','Uranyx A17 Pro Max 12.128 - Vermelho (SP)',{position:8,price_table:{department:'Celular',pricing_id:M128_LINHA}}),
 lp('z0400','Uranyx C68 Plus 24.512 - Azul AVULSO SALVADO',{position:7,details:{version:1,status:'inactive'}}),
 lp('z2823','Uranyx C2 16.128 - Dourado AVULSO',{position:6}),
 lp('b001','Kit 6 Malas Lisa M2 - Branco',{position:5,price_table:{department:'Mala',pricing_id:M128_MALA}}),
 lp('v001.sp','Só com vídeos',{position:4,price_table:{department:'Celular',pricing_id:M128_VIDEO}}),
 lp('e001.sp','Pastas vazias',{position:3,price_table:{department:'Celular',pricing_id:M128_VAZIA}}),
];
const m128Order=['dg115.ci','dg115.sp','z0400','z2823','b001','v001.sp','e001.sp'];
function m128Row(sku){
 const none={sku_base:sku,cor_id:null,cor:null,condicao_ids:[],condicao_nomes:[],margem_min:null,margem_min_herdada:0.18,centro_custo:null,centro_custo_herdado:null,tem_linha:false,categoria_venda:null,categoria_venda_ativa:null,condicao_resumo:'—',condicao_vigente:false,condicao_piso:null,fotos_count:null,videos_count:null,foto:false,embalagem:false,embalagens_count:null};
 const linha={tem_linha:true,fotos_count:0,videos_count:0,embalagens_count:null};
 const base=String(sku).replace(/\.(cd|ci|pi|ra|sa|sp)$/,'');
 return {...none,sku_base:base,...({
  dg115:{...linha,fotos_count:3,videos_count:4,foto:true},
  z0400:{condicao_ids:['K-AV','K-SA'],condicao_nomes:['Avulso','Salvado'],condicao_resumo:'até 30/11 · piso 5%',condicao_vigente:true,condicao_piso:0.05},
  z2823:{condicao_ids:['K-AV'],condicao_nomes:['Avulso']},
  b001:{...linha,fotos_count:1,foto:true,embalagem:true,embalagens_count:1},
  v001:{...linha,videos_count:2,embalagem:true,embalagens_count:3},
  e001:{...linha,embalagem:true,embalagens_count:0},
 }[base]||{})};
}
async function m128Page({embedded=true,consulta,saved}={}){
 const parent={posted:[],postMessage(m,origin){this.posted.push([JSON.parse(JSON.stringify(m)),origin]);}};
 const e=await listPage({products:m128Rows(),categories:[],consulta,
  routes:{'/api/produto-regras/lista':body=>({body:{produtos:Object.fromEntries(body.produtos.map(i=>[i.sku,m128Row(i.sku)])),ignorados:[],pode_editar:true}})},
  beforeOpen:win=>{
   if(embedded){Object.defineProperty(win,'parent',{configurable:true,get:()=>parent});win.document.body.classList.add('embedded');}
   if(saved)win.localStorage.setItem('erp.produtos2.colunas',saved);
  }});
 e.parent=parent;
 e.from=(data,source=parent,origin='http://127.0.0.1:8765')=>{const ev=new e.dom.window.Event('message');Object.defineProperties(ev,{data:{value:data},source:{value:source},origin:{value:origin}});e.dom.window.dispatchEvent(ev);};
 e.selo=(sku,key)=>e.cell(sku,key)?.querySelector('.p2-list-midia,.p2-list-midia-none');
 return e;
}

test('M-127/M-200: "Condição" in the Layout — first and on at first (M-200), the conditions A–Z in one line, blank without, and "Foto" is now "Fotos"',async()=>{
 const e=await m128Page(),d=e.document;
 // M-200 (30/11/2026): quem nunca mexeu no Layout vê Descrição, Condição, Cor, Código, Modelo, Custo, Estoque
 // (o Modelo também é do padrão desde 30/11/2026). M-212: + Produto modelo antes da Cor; Modelo do certificado.
 assert.deepEqual(e.heads(),['','Descrição','Condição','Produto modelo','Cor','Código','Modelo do certificado','Custo','Estoque'],'quem nunca mexeu no Layout vê a Condição logo depois da Descrição');
 assert.deepEqual([...e.layout().querySelectorAll('[data-layout-column]')].map(i=>[i.dataset.layoutColumn,i.closest('label').textContent]),[
  ['condicao','Condição'],['produto_modelo','Produto modelo'],['cor','Cor'],['code','Código (SKU)'],['model','Modelo do certificado'],['number','Número'],['category','Categoria'],['sale_category','Categoria de venda'],['prioridade','Prioridade'],
  ['cost_center','Centro de custo'],['special','Condição de venda'],['cost','Custo'],['photo','Fotos'],['packaging','Embalagem'],['stock','Estoque'],
  ['certificado','Certificado'],['composicao','Composição'],['dimensoes','Dimensões'],['duimp','DUIMP'],['formato','Formato'],['garantia','Garantia']],
  'Condição na 1ª linha (M-200); Fotos no lugar de Foto (a chave photo continua)');
 assert.doesNotMatch(e.layout().textContent,/Margem/);
 assert.equal(e.layout().querySelector('[data-layout-column=min_margin],[data-layout-filter=min_margin]'),null);
 e.column('photo',true);
 assert.deepEqual(e.heads(),['','Descrição','Condição','Produto modelo','Cor','Código','Modelo do certificado','Custo','Fotos','Estoque']);
 assert.ok(d.querySelector('.product-list thead th[data-column=condicao]').classList.contains('p2-num'),'cabeçalho alinhado como o da Cor');
 assert.ok(d.querySelector('.product-list col.p2-col-condicao'));
 assert.equal(d.querySelector('.product-list col:nth-child(3)').className,'p2-col-condicao','logo depois da Descrição');
 assert.equal(d.querySelector('.product-list table.p2-list').style.minWidth,`${32+280+110+130+90+130+156+110+90+110}px`,'Condição com 110px, Fotos com 90px');
 // O exemplo do pedido: z0400 com Avulso e Salvado; dg115.ci sem condição (o "Novo" do Bling não entra).
 const z=e.cell('z0400','condicao');
 assert.equal(z.textContent,'Avulso, Salvado');assert.equal(z.title,'Avulso, Salvado','o texto inteiro na dica, se cortar');assert.ok(z.classList.contains('p2-num'));
 assert.equal(z.querySelector('*'),null,'só o texto, numa linha (a célula corta com reticências)');
 assert.equal(e.text('dg115.ci','condicao'),'—','M-363: vazio, em toda coluna, é "—"');assert.equal(e.cell('dg115.ci','condicao').hasAttribute('title'),false);
 assert.equal(e.text('z2823','condicao'),'Avulso');
 assert.doesNotMatch(e.text('z0400','condicao'),/piso|30\/11/,'não é a Condição de venda');
 // Desligar tira a coluna; a escolha fica guardada pela chave nova.
 e.column('condicao',false);
 assert.deepEqual(e.heads(),['','Descrição','Produto modelo','Cor','Código','Modelo do certificado','Custo','Fotos','Estoque']);
 const saved=JSON.parse(e.dom.window.localStorage.getItem('erp.produtos2.colunas'));
 assert.equal(saved.condicao,false);assert.equal(saved.photo,true);assert.equal('min_margin' in saved,false);
});

test('M-127: Filtrar on Condição has one box per condition A–Z (never "Avulso, Salvado"), keeps who has at least one checked, and works with the column off',async()=>{
 const e=await m128Page(),d=e.document;
 assert.deepEqual(e.values('condicao'),[['Avulso',true],['Salvado',true],['(em branco)',true]],'uma por condição e, como na Cor, o "(em branco)" de quem não tem nenhuma');
 assert.equal(e.link('condicao').textContent,'Filtrar');assert.equal(e.filter('condicao').getAttribute('aria-label'),'Filtrar Condição');
 // O exemplo do pedido: Salvado → o z0400 aparece e o dg115.ci não (a coluna nem precisa estar à vista).
 e.only('condicao',['Salvado']);
 assert.deepEqual(listed(d),['z0400']);assert.equal(e.pager(),'1–1 de 1');
 assert.equal(e.link('condicao').textContent,'Filtro ligado');assert.ok(d.querySelector('[data-bar-menu=layout]').classList.contains('is-filtered'));
 e.only('condicao',['Avulso']);assert.deepEqual(listed(d),['z0400','z2823'],'pelo menos uma das marcadas');
 e.only('condicao',['(em branco)']);assert.deepEqual(listed(d),['dg115.ci','dg115.sp','b001','v001.sp','e001.sp']);
 e.only('condicao',[]);assert.deepEqual(listed(d),[],'nada marcado: nenhum produto');
 // Desmarcar só o Avulso: o z0400 continua (tem Salvado); o z2823 sai.
 e.all('condicao');e.change(e.filter('condicao').querySelector('[data-layout-value=condicao][value="Avulso"]'),false);
 assert.deepEqual(listed(d),m128Order.filter(s=>s!=='z2823'));
 e.all('condicao');assert.deepEqual(listed(d),m128Order);assert.equal(e.link('condicao').textContent,'Filtrar');
 assert.ok(!d.querySelector('[data-bar-menu=layout]').classList.contains('is-filtered'));
});

test('M-127: a choice saved with "Margem mínima" just stops showing it — the other columns stay, and it is gone from the saved choice on the next change',async()=>{
 const e=await m128Page({saved:'{"cor":true,"code":true,"min_margin":true,"special":true,"cost":true,"photo":true,"stock":true}'}),d=e.document;
 // M-200: a Condição não estava na escolha guardada → segue o padrão novo (ligada), logo depois da
 // Descrição; o Modelo também não estava: segue o padrão, que desde 30/11/2026 é ligado. M-212: sem a Modelo
 // guardada, a Produto modelo também segue o padrão (ligada).
 assert.deepEqual(e.heads(),['','Descrição','Condição','Produto modelo','Cor','Código','Modelo do certificado','Condição de venda','Custo','Fotos','Estoque']);
 assert.equal(d.querySelector('.product-list col.p2-col-min_margin,.product-list [data-column=min_margin]'),null);
 assert.deepEqual(listed(d),m128Order,'nenhum filtro escondido');assert.ok(!d.querySelector('[data-bar-menu=layout]').classList.contains('is-filtered'));
 e.column('model',true);
 const saved=JSON.parse(e.dom.window.localStorage.getItem('erp.produtos2.colunas'));
 assert.equal('min_margin' in saved,false);assert.equal(saved.model,true);assert.equal(saved.special,true);assert.equal(saved.condicao,true);assert.equal(saved.produto_modelo,true);
 assert.equal(Object.keys(saved).length,21);
});

test('M-128: Fotos and Embalagem show a short selo with the count ("3 fotos", "2 vídeos", "3 arquivos") or "—" in grey without a file',async()=>{
 const e=await m128Page(),d=e.document;
 e.column('photo',true);e.column('packaging',true);
 assert.deepEqual(e.heads(),['','Descrição','Condição','Produto modelo','Cor','Código','Modelo do certificado','Custo','Fotos','Embalagem','Estoque']);
 // dg115.ci: "3 fotos" (os 4 vídeos só na dica) e Embalagem "—" (sem pasta).
 const f=e.selo('dg115.ci','photo');
 assert.equal(f.tagName,'BUTTON');assert.equal(f.type,'button');assert.equal(f.className,'p2-list-midia');
 assert.equal(f.textContent,'3 fotos');assert.equal(f.title,'Abrir as fotos: 3 fotos e 4 vídeos');
 assert.equal(f.dataset.p2ListMidia,'fotos');assert.equal(f.dataset.pricingId,M128_LINHA);
 const none=e.selo('dg115.ci','packaging');
 assert.equal(none.tagName,'SPAN');assert.equal(none.className,'p2-list-midia-none');assert.equal(none.textContent,'—');assert.equal(none.hasAttribute('title'),false);
 // z2823 (sem linha na Tabela de Preços): "—" nas duas, sem clique.
 assert.deepEqual(['photo','packaging'].map(k=>[e.text('z2823',k),e.selo('z2823',k).className,e.cell('z2823',k).querySelector('button')]),[['—','p2-list-midia-none',null],['—','p2-list-midia-none',null]]);
 // 1 foto sem vídeo; 1 arquivo; só vídeos; pastas vazias ("Sim" de antes na Embalagem vira "—").
 const pair=(sku,key)=>[e.selo(sku,key).textContent,e.selo(sku,key).title];
 assert.deepEqual(pair('b001','photo'),['1 foto','Abrir as fotos: 1 foto']);
 assert.deepEqual(pair('b001','packaging'),['1 arquivo','Abrir a embalagem: 1 arquivo']);
 assert.deepEqual(pair('v001.sp','photo'),['2 vídeos','Abrir as fotos: 2 vídeos'],'só vídeos, sem foto');
 assert.deepEqual(pair('v001.sp','packaging'),['3 arquivos','Abrir a embalagem: 3 arquivos']);
 assert.deepEqual(['photo','packaging'].map(k=>[e.text('e001.sp',k),e.cell('e001.sp',k).querySelector('button')]),[['—',null],['—',null]],'pasta que existe mas está vazia');
 // Centralizadas como o Código, sem dica na célula, e as linhas iguais às outras (nada novo no tr).
 for(const sku of m128Order)for(const k of ['photo','packaging']){const td=e.cell(sku,k);assert.ok(td.classList.contains('p2-num'));assert.equal(td.hasAttribute('title'),false);assert.equal(td.children.length,1);}
 assert.ok([...d.querySelectorAll('.product-list tbody tr')].every(tr=>!tr.className&&!tr.hasAttribute('style')));
 // A lista não ganha "+ Adicionar" (o envio continua pelo cadastro).
 assert.doesNotMatch(d.querySelector('.product-list table.p2-list').textContent,/Adicionar|Sim|Não/);
});

test('M-128: clicking the selo only asks the frame for the cadastro window (line + tab) — no cadastro, no checkbox, no stock — and what the window changes comes back',async()=>{
 const e=await m128Page(),d=e.document;
 e.column('photo',true);e.column('packaging',true);
 e.selo('dg115.ci','photo').click();e.selo('v001.sp','packaging').click();e.selo('v001.sp','photo').click();await tick();
 assert.deepEqual(e.parent.posted,[
  [{tipo:'erp-abrir-midias',pricing_id:M128_LINHA,aba:'fotos'},'http://127.0.0.1:8765'],
  [{tipo:'erp-abrir-midias',pricing_id:M128_VIDEO,aba:'embalagens'},'http://127.0.0.1:8765'],
  [{tipo:'erp-abrir-midias',pricing_id:M128_VIDEO,aba:'fotos'},'http://127.0.0.1:8765'],
 ],'a mesma mensagem que o quadro Fotos / Embalagem do cadastro manda');
 assert.notEqual(d.body.dataset.productEditor,'true','não abriu o cadastro');assert.ok(d.querySelector('.product-list table.p2-list'));
 assert.equal(barCount(d),'7 produtos · 0 selecionados','não marcou a caixinha');
 assert.equal(e.called('/api/erp-local/stock-movements').length,0,'não abriu o estoque');assert.equal(d.querySelectorAll('.p2-stock-cell.is-open').length,0);
 assert.equal(e.requests.length,0,'nada gravado');
 // "—" não tem clique.
 e.cell('dg115.ci','packaging').querySelector('.p2-list-midia-none').click();e.cell('z2823','photo').firstElementChild.click();
 assert.equal(e.parent.posted.length,3);
 // A janela devolve o que mudou (só da própria moldura): os dois produtos da mesma linha trocam na hora,
 // sem pedir a lista de novo.
 e.from({tipo:'erp-midias',pricing_id:M128_LINHA,campos:{embalagens_count:5}},{postMessage(){}});
 e.from({tipo:'erp-midias',pricing_id:M128_LINHA,campos:{embalagens_count:9}},e.parent,'https://outro.test');
 assert.equal(e.text('dg115.ci','packaging'),'—');
 e.from({tipo:'erp-midias',pricing_id:M128_LINHA,campos:{embalagens_path:'/Celular/A17/Embalagens',embalagens_count:2,fotos_count:4}});
 assert.deepEqual(['dg115.ci','dg115.sp'].map(s=>[e.text(s,'photo'),e.text(s,'packaging')]),[['4 fotos','2 arquivos'],['4 fotos','2 arquivos']]);
 assert.equal(e.selo('dg115.ci','photo').title,'Abrir as fotos: 4 fotos e 4 vídeos');
 assert.equal(e.selo('dg115.ci','packaging').title,'Abrir a embalagem: 2 arquivos');
 assert.deepEqual(['photo','packaging'].map(k=>e.text('b001',k)),['1 foto','1 arquivo'],'as outras linhas não mudam');
 e.from({tipo:'erp-midias',pricing_id:M128_VIDEO,campos:{videos_count:0,fotos_count:0}});
 assert.equal(e.text('v001.sp','photo'),'—','a janela esvaziou a pasta');
 assert.equal(e.called('/api/produto-regras/lista').length,1);
 // Funciona no modo Consulta (é a moldura do DaVinci, não a trava do ERP).
 const c=await m128Page({consulta:{active:true}});c.column('photo',true);
 c.selo('dg115.ci','photo').click();assert.deepEqual(c.parent.posted,[[{tipo:'erp-abrir-midias',pricing_id:M128_LINHA,aba:'fotos'},'http://127.0.0.1:8765']]);
});

test('M-128: with the ERP opened at /erp (outside the frame) the selo shows the count without click and without the tip',async()=>{
 const e=await m128Page({embedded:false}),d=e.document;
 e.column('photo',true);e.column('packaging',true);
 const s=e.selo('dg115.ci','photo');
 assert.equal(s.tagName,'SPAN');assert.equal(s.className,'p2-list-midia');assert.equal(s.textContent,'3 fotos');assert.equal(s.hasAttribute('title'),false);
 assert.deepEqual(['b001','v001.sp'].map(k=>e.text(k,'packaging')),['1 arquivo','3 arquivos']);
 assert.equal(d.querySelectorAll('.product-list tbody button.p2-list-midia,.product-list tbody [data-p2-list-midia]').length,0);
 s.click();assert.equal(e.parent.posted.length,0);
 assert.notEqual(d.body.dataset.productEditor,'true');
});

// M-138…M-140 (28/11/2026): "Filtrar" em Fotos/Embalagem, Estoque e Custo no menu Layout, nos
// exemplos dos pedidos. Os filtros que já existiam (M-116/M-127) ficam como eram.
// M-200: a Condição é a 1ª linha (e a 1ª coluna depois da Descrição).
// M-229: + Certificado, Composição, Dimensões, DUIMP, Formato e Garantia, depois de Estoque.
const layoutRowsOrder=['condicao','produto_modelo','cor','code','model','number','category','sale_category','prioridade','cost_center','special','cost','photo','packaging','stock','certificado','composicao','dimensoes','duimp','formato','garantia'];
test('M-138: Filtrar on Fotos and Embalagem — two fixed boxes each, video only is "Sem fotos", with the columns off, together with the others',async()=>{
 const e=await m128Page(),d=e.document;
 assert.deepEqual(e.heads(),['','Descrição','Condição','Produto modelo','Cor','Código','Modelo do certificado','Custo','Estoque'],'as duas colunas escondidas, como no padrão');
 assert.deepEqual([...e.layout().querySelectorAll('[data-layout-row]')].map(r=>r.dataset.layoutRow),layoutRowsOrder,'a ordem das linhas não muda');
 for(const key of ['photo','packaging']){
  const link=e.link(key);
  assert.equal(link.textContent,'Filtrar');assert.ok(link.classList.contains('p2-layout-link'));assert.equal(link.closest('[data-layout-row]').dataset.layoutRow,key);
  const box=e.filter(key);
  assert.equal(box.previousElementSibling.dataset.layoutRow,key,'a caixinha logo abaixo da linha');
  assert.deepEqual([...box.querySelectorAll('.catalog-bar-menu-head button')].map(b=>b.textContent),['Marcar todas','Limpar']);
 }
 assert.equal(e.filter('photo').getAttribute('aria-label'),'Filtrar Fotos');assert.equal(e.filter('packaging').getAttribute('aria-label'),'Filtrar Embalagem');
 // Fixas, A–Z, as duas sempre: "3 fotos", "2 vídeos" e "—" não viram opção.
 assert.deepEqual(e.values('photo'),[['Com fotos',true],['Sem fotos',true]]);
 assert.deepEqual(e.values('packaging'),[['Com embalagem',true],['Sem embalagem',true]]);
 assert.doesNotMatch(e.filter('photo').textContent+e.filter('packaging').textContent,/vídeo|arquivo|\d|—|em branco/);
 // O exemplo do pedido: desmarcar "Com fotos".
 e.change(e.filter('photo').querySelector('[data-layout-value=photo][value="Com fotos"]'),false);
 assert.deepEqual(listed(d),['z0400','z2823','v001.sp','e001.sp'],'sem linha, só vídeo e pasta vazia');
 assert.equal(barCount(d),'4 produtos · 0 selecionados');assert.equal(e.pager(),'1–4 de 4');
 assert.equal(e.link('photo').textContent,'Filtro ligado');assert.ok(e.link('photo').classList.contains('is-on'));
 assert.ok(d.querySelector('[data-bar-menu=layout]').classList.contains('is-filtered'),'borda azul no Layout');
 // Só vídeo cai em "Sem fotos" e o selo continua "2 vídeos".
 e.column('photo',true);assert.equal(e.text('v001.sp','photo'),'2 vídeos');e.column('photo',false);
 e.only('photo',['Com fotos']);assert.deepEqual(listed(d),['dg115.ci','dg115.sp','b001']);
 e.only('photo',[]);assert.deepEqual(listed(d),[],'nada marcado: nenhum produto');
 e.all('photo');assert.deepEqual(listed(d),m128Order);assert.equal(e.link('photo').textContent,'Filtrar');
 assert.ok(!d.querySelector('[data-bar-menu=layout]').classList.contains('is-filtered'));
 // Embalagem pela contagem (o número do selo): "Sem embalagem" = sem pasta, pasta vazia ou sem linha.
 e.only('packaging',['Com embalagem']);assert.deepEqual(listed(d),['b001','v001.sp']);
 e.only('packaging',['Sem embalagem']);assert.deepEqual(listed(d),['dg115.ci','dg115.sp','z0400','z2823','e001.sp']);
 assert.equal(e.link('packaging').textContent,'Filtro ligado');
 // Soma (E) com o outro, com a barra e com a busca.
 e.only('photo',['Sem fotos']);assert.deepEqual(listed(d),['z0400','z2823','e001.sp']);
 onlyThese(e.dom,d,'situation',['Ativo']);assert.deepEqual(listed(d),['z2823','e001.sp']);allOf(d,'situation');
 searchFor(e.dom,d,'C2 16');assert.deepEqual(listed(d),['z2823']);searchFor(e.dom,d,'');
 // A janela da moldura muda uma contagem com o filtro ligado: a lista e o contador acompanham.
 e.all('packaging');assert.deepEqual(listed(d),['z0400','z2823','v001.sp','e001.sp']);
 e.from({tipo:'erp-midias',pricing_id:M128_VIDEO,campos:{fotos_count:2}});
 assert.deepEqual(listed(d),['z0400','z2823','e001.sp'],'v001.sp ganhou fotos: sai de "Sem fotos"');assert.equal(barCount(d),'3 produtos · 0 selecionados');
 e.from({tipo:'erp-midias',pricing_id:M128_VAZIA,campos:{fotos_count:1}});
 assert.deepEqual(listed(d),['z0400','z2823']);
 // Nenhuma chamada nova ao DaVinci (as contagens já vêm na lista).
 assert.equal(e.called('/api/produto-regras/lista').length,1);assert.equal(e.requests.length,0,'nada gravado');
 // As chaves das colunas e o Layout guardado não mudam (ninguém mexeu nas colunas além do photo).
 assert.deepEqual(Object.keys(JSON.parse(e.dom.window.localStorage.getItem('erp.produtos2.colunas'))),layoutRowsOrder);
});

test('M-138: "(em branco)" only for products without the DaVinci data, at the end — never "Sem fotos" while loading — and the filter follows when the counts arrive or change',async()=>{
 // Sem resposta pelo produto (z2819, ignorado pelo DaVinci de mentira): "(em branco)" no fim.
 const a=await listPage();
 assert.deepEqual(a.values('photo'),[['Com fotos',true],['Sem fotos',true],['(em branco)',true]]);
 assert.deepEqual(a.values('packaging'),[['Com embalagem',true],['Sem embalagem',true],['(em branco)',true]]);
 a.only('photo',['(em branco)']);assert.deepEqual(listed(a.document),['z2819']);
 a.only('photo',['Sem fotos']);assert.deepEqual(listed(a.document),['dg054.sp+a004.sp+a019.sp','a001.sp','x.serv'],'a001 só com vídeos');
 a.only('packaging',['Com embalagem']);assert.deepEqual(listed(a.document),['a001.sp']);
 // Sem permissão (ou erro): todos sem dado, só "(em branco)" passa quando "Com"/"Sem" saem.
 const fake=listDavinci();fake.listStatus=403;
 const b=await listPage({routes:fake.routes});
 assert.deepEqual(b.values('photo'),[['Com fotos',true],['Sem fotos',true],['(em branco)',true]]);
 b.only('photo',['Com fotos','Sem fotos']);assert.deepEqual(listed(b.document),[],'ninguém tem dado: não vira "Sem fotos"');
 b.only('photo',['(em branco)']);assert.deepEqual(listed(b.document),listOrder);
 // Durante a carga, todos em "(em branco)"; a lista acompanha quando a resposta chega e no Atualizar.
 let release,counts={dg115:3,a001:0};
 const reply=body=>({body:{produtos:Object.fromEntries(body.produtos.map(i=>{const base=i.sku.replace(/\.(ci|sp)$/,'');return [i.sku,{sku_base:base,fotos_count:counts[base]??null,videos_count:null,embalagens_count:null}];})),ignorados:[],pode_editar:true}});
 const c=await listPage({routes:{'/api/produto-regras/lista':body=>new Promise(r=>{release=()=>r(reply(body));})}}),d=c.document;
 assert.deepEqual(c.values('photo'),[['Com fotos',true],['Sem fotos',true],['(em branco)',true]]);
 c.change(c.filter('photo').querySelector('[data-layout-value=photo][value="Com fotos"]'),false);
 assert.deepEqual(listed(d),listOrder,'ainda sem resposta: ninguém sai');
 release();await tick(8);
 assert.deepEqual(listed(d),['dg054.sp+a004.sp+a019.sp','a001.sp','z2819','x.serv'],'a resposta chegou: o filtro vale');
 assert.equal(barCount(d),'4 produtos · 0 selecionados');
 assert.deepEqual(c.values('photo'),[['Com fotos',false],['Sem fotos',true]],'sem produto sem dado: sem "(em branco)"');
 counts={dg115:0,a001:2};
 d.querySelector('#catalog-search [data-products-refresh]').click();await tick(8);release();await tick(8);
 assert.deepEqual(listed(d),['dg115.ci','dg115.sp','dg054.sp+a004.sp+a019.sp','z2819','x.serv'],'Atualizar trouxe contagens novas');
 assert.equal(c.link('photo').textContent,'Filtro ligado');
});

test('M-139: Filtrar on Estoque is the same filter as the Estoque button of the bar — Negativo/Positivo/Zerado, one state, and the Layout lights up from either',async()=>{
 const neg=lp('n001.sp','Saldo negativo',{position:1,balances:[{depot:'geral',physical:'0',reserved:'2',available:'-2'}]});
 const zero=lp('z001.sp','Saldo zero',{position:0,balances:[{depot:'geral',physical:'0',reserved:'0',available:'0'}]});
 const e=await listPage({products:[...listRows(),neg,zero]}),d=e.document,all=[...listOrder,'n001.sp','z001.sp'];
 e.column('stock',false);assert.equal(e.heads().includes('Estoque'),false,'vale com a coluna escondida');
 assert.equal(e.link('stock').textContent,'Filtrar');assert.ok(e.link('stock').classList.contains('p2-layout-link'));
 assert.deepEqual([...e.layout().querySelectorAll('[data-layout-row]')].map(r=>r.dataset.layoutRow),layoutRowsOrder);
 const box=e.filter('stock');
 assert.equal(box.previousElementSibling.dataset.layoutRow,'stock');assert.equal(box.getAttribute('aria-label'),'Filtrar Estoque');
 assert.deepEqual([...box.querySelectorAll('.catalog-bar-menu-head button')].map(b=>b.textContent),['Marcar todas','Limpar']);
 assert.deepEqual(e.values('stock'),[['Negativo',true],['Positivo',true],['Zerado',true]],'A–Z, sem "(em branco)"');
 assert.deepEqual([...box.querySelectorAll('[data-layout-value]')].map(i=>i.value),['N','P','Z'],'as chaves de sempre');
 // O exemplo do pedido: desmarcar "Zerado" no Layout (o serviço, célula "—", é Zerado).
 e.change(e.filter('stock').querySelector('[data-layout-value=stock][value=Z]'),false);
 assert.deepEqual(listed(d),['dg115.ci','dg115.sp','dg054.sp+a004.sp+a019.sp','a001.sp','z2819','n001.sp']);
 assert.equal(barButton(d,'stock').textContent.trim(),'Estoque (2)');
 assert.equal(e.link('stock').textContent,'Filtro ligado');assert.ok(e.link('stock').classList.contains('is-on'));
 assert.ok(d.querySelector('[data-bar-menu=layout]').classList.contains('is-filtered'));
 // Um estado só: a barra mostra o mesmo; "Marcar todas" na barra volta tudo e o Layout volta a "Filtrar".
 assert.deepEqual([...openMenu(d,'stock').querySelectorAll('[data-catalog-option]')].map(i=>[i.closest('label').textContent.trim(),i.checked]),[['Negativo',true],['Positivo',true],['Zerado',false]]);
 allOf(d,'stock');
 assert.deepEqual(listed(d),all);assert.equal(barButton(d,'stock').textContent.trim(),'Estoque');
 assert.equal(e.link('stock').textContent,'Filtrar');assert.ok(!d.querySelector('[data-bar-menu=layout]').classList.contains('is-filtered'));
 assert.deepEqual(e.values('stock'),[['Negativo',true],['Positivo',true],['Zerado',true]]);
 // Pela barra: só "Positivo" — "Estoque (1)", o Layout acende (antes não acendia) e mostra a mesma escolha.
 onlyThese(e.dom,d,'stock',['Positivo']);
 assert.equal(barButton(d,'stock').textContent.trim(),'Estoque (1)');
 assert.deepEqual(listed(d),['dg115.ci','dg115.sp','dg054.sp+a004.sp+a019.sp','a001.sp','z2819']);
 assert.ok(d.querySelector('[data-bar-menu=layout]').classList.contains('is-filtered'),'o filtro feito pela barra acende o Layout');
 assert.deepEqual(e.values('stock'),[['Negativo',false],['Positivo',true],['Zerado',false]]);assert.equal(e.link('stock').textContent,'Filtro ligado');
 // "Marcar todas" e "Limpar" do Layout mexem no mesmo estado.
 e.all('stock');assert.equal(barButton(d,'stock').textContent.trim(),'Estoque');assert.deepEqual(listed(d),all);
 e.filter('stock').querySelector('[data-layout-filter-none=stock]').click();
 assert.equal(barButton(d,'stock').textContent.trim(),'Estoque (0)');assert.deepEqual(listed(d),[]);
 e.only('stock',['Negativo']);assert.deepEqual(listed(d),['n001.sp']);assert.equal(barButton(d,'stock').textContent.trim(),'Estoque (1)');
 e.only('stock',['Zerado']);assert.deepEqual(listed(d),['x.serv','z001.sp'],'serviço (—) e saldo zero');
 e.all('stock');
 // Cada mudança volta à página 1 e limpa a seleção, no Layout e na barra.
 e.pick('dg115.ci');assert.equal(barCount(d),`${all.length} produtos · 1 selecionado`);
 e.change(e.filter('stock').querySelector('[data-layout-value=stock][value=N]'),false);
 assert.equal(barCount(d),`${all.length-1} produtos · 0 selecionados`);
 e.pick('dg115.ci');onlyThese(e.dom,d,'stock',['Negativo','Positivo','Zerado']);assert.equal(barCount(d),`${all.length} produtos · 0 selecionados`);
 // Tags, Categoria e Situação da barra continuam sem acender o Layout.
 onlyThese(e.dom,d,'tag',['.sp']);onlyThese(e.dom,d,'situation',['Ativo']);onlyThese(e.dom,d,'category',['Mala']);
 assert.ok(!d.querySelector('[data-bar-menu=layout]').classList.contains('is-filtered'));
 allOf(d,'tag');allOf(d,'situation');allOf(d,'category');
 // O Excel continua com a escolha dele (abre tudo marcado), só com as palavras novas.
 onlyThese(e.dom,d,'stock',['Positivo']);
 d.querySelector('[data-bar-menu=excel]').click();
 const excel=d.querySelector('[data-bar-menu-box=excel] [data-excel-column=stock]');
 assert.deepEqual([...excel.querySelectorAll('[data-excel-option]')].map(i=>[i.closest('label').textContent.trim(),i.checked]),[['Negativo',true],['Positivo',true],['Zerado',true]]);
 assert.equal(barButton(d,'stock').textContent.trim(),'Estoque (1)','o filtro da tela não mudou');
});

const costRows=()=>[
 lp('c630.sp','Custo 630',{position:9,cost_price:'630.0000'}),
 lp('c62999.sp','Custo 629,995',{position:8,cost_price:'629.9950'}),
 lp('c500.sp','Custo 500',{position:7,cost_price:'500.0000'}),
 lp('c1000.sp','Custo mil',{position:6,cost_price:'1000.0000'}),
 lp('c1318.sp','Custo 1.318',{position:5,cost_price:'1318.0000'}),
 lp('c32380.sp','O maior custo',{position:4,cost_price:'32380.0000'}),
 lp('c0.sp','Custo zero',{position:3,cost_price:'0.0000'}),
 lp('cnull.sp','Sem custo',{position:2,cost_price:null}),
 lp('c63050.sp','Custo 630,50',{position:1,cost_price:'630.5000'}),
];
const costOrder=['c630.sp','c62999.sp','c500.sp','c1000.sp','c1318.sp','c32380.sp','c0.sp','cnull.sp','c63050.sp'];
async function costPage(extra=[]){
 const e=await listPage({products:[...costRows(),...extra],categories:[]});
 e.op=label=>{const i=[...e.filter('cost').querySelectorAll('[data-layout-cost-op]')].find(i=>i.closest('label').textContent===label);assert.ok(i,label);e.change(i,true);};
 e.ops=()=>[...e.filter('cost').querySelectorAll('[data-layout-cost-op]')].map(i=>[i.closest('label').textContent,i.checked]);
 return e;
}
test('M-140: Filtrar on Custo — "Igual a" / "Maior que" / "Menor que" and a value in R$, compared in cents with the cost rounded as the cell shows',async()=>{
 const e=await costPage(),d=e.document,w=e.dom.window;
 assert.equal(e.link('cost').textContent,'Filtrar');assert.ok(e.link('cost').classList.contains('p2-layout-link'));
 assert.deepEqual([...e.layout().querySelectorAll('[data-layout-row]')].map(r=>r.dataset.layoutRow),layoutRowsOrder);
 const box=e.filter('cost');
 assert.equal(box.previousElementSibling.dataset.layoutRow,'cost');assert.equal(box.getAttribute('aria-label'),'Filtrar Custo');
 // Bolinhas de uma escolha só, A–Z, começando em "Igual a"; sem "Marcar todas · Limpar".
 assert.deepEqual(e.ops(),[['Igual a',true],['Maior que',false],['Menor que',false]]);
 assert.ok([...box.querySelectorAll('[data-layout-cost-op]')].every(i=>i.type==='radio'&&i.name==='p2-layout-custo'));
 assert.equal(box.querySelector('.catalog-bar-menu-head,[data-layout-filter-all],[data-layout-filter-none],[type=checkbox]'),null);
 // Abaixo das bolinhas, numa linha: "R$" e a caixa (placeholder 0,00, até 12 letras).
 const line=box.querySelector('label.p2-layout-number.p2-layout-cost');
 assert.ok(line.previousElementSibling.matches('.p2-layout-ops'),'depois das bolinhas');
 assert.deepEqual([...line.children].map(c=>[c.tagName,c.textContent]),[['SPAN','R$'],['INPUT','']]);
 const input=line.querySelector('[data-layout-number=cost]');
 assert.equal(input.placeholder,'0,00');assert.equal(input.maxLength,12);assert.equal(input.getAttribute('inputmode'),'decimal');assert.equal(input.getAttribute('aria-label'),'Custo em R$');
 // Vale com a coluna escondida.
 e.column('cost',false);assert.equal(e.heads().includes('Custo'),false);
 // "Igual a" 630: o 629,9950 (célula "630,00") entra; o 630,50 não.
 e.number('cost','630');
 assert.deepEqual(listed(d),['c630.sp','c62999.sp']);assert.equal(barCount(d),'2 produtos · 0 selecionados');
 assert.equal(e.link('cost').textContent,'Filtro ligado');assert.ok(e.link('cost').classList.contains('is-on'));
 assert.ok(d.querySelector('[data-bar-menu=layout]').classList.contains('is-filtered'));
 // "Maior que" e "Menor que" não incluem o igual; custo vazio não passa em nenhuma.
 e.op('Maior que');assert.deepEqual(listed(d),['c1000.sp','c1318.sp','c32380.sp','c63050.sp'],'629,9950 não passa em "Maior que" 630');
 assert.deepEqual(e.ops(),[['Igual a',false],['Maior que',true],['Menor que',false]]);
 e.op('Menor que');assert.deepEqual(listed(d),['c500.sp','c0.sp']);
 e.number('cost','500');assert.deepEqual(listed(d),['c0.sp'],'500,00 não é menor que 500');
 e.op('Maior que');assert.deepEqual(listed(d),['c630.sp','c62999.sp','c1000.sp','c1318.sp','c32380.sp','c63050.sp'],'nem maior');
 e.op('Igual a');assert.deepEqual(listed(d),['c500.sp']);
 // "0" vale: custo zero (não o vazio).
 e.number('cost','0');assert.deepEqual(listed(d),['c0.sp']);
 // Os dois formatos; "R$" na frente é ignorado.
 for(const [typed,expected] of [
  ['630,5',['c63050.sp']],['630,50',['c63050.sp']],['630.50',['c63050.sp']],['630.5',['c63050.sp']],['R$ 630,50',['c63050.sp']],['R$630',['c630.sp','c62999.sp']],[' 630 ',['c630.sp','c62999.sp']],
  ['1.000',['c1000.sp']],['1000',['c1000.sp']],['1.000,00',['c1000.sp']],['1.318',['c1318.sp']],['1.318,0',['c1318.sp']],['32.380,00',['c32380.sp']],['32380.00',['c32380.sp']],['1.000.000',[]],
 ]){e.number('cost',typed);assert.deepEqual(listed(d),expected,typed);assert.equal(e.link('cost').textContent,'Filtro ligado',typed);}
 // Qualquer outra coisa = sem filtro, como a caixa vazia.
 for(const typed of ['','-5','abc','1e3','1.0000','1,000','1.00.000','630,505','1.31,5','R$','12,3,4','0x10']){
  e.number('cost',typed);assert.deepEqual(listed(d),costOrder,`"${typed}" sem filtro`);assert.equal(e.link('cost').textContent,'Filtrar',typed);
 }
 assert.ok(!d.querySelector('[data-bar-menu=layout]').classList.contains('is-filtered'));
 // Digitando: vale 250 ms depois da última tecla, e o cursor fica no campo.
 const typed=e.filter('cost').querySelector('[data-layout-number=cost]');typed.focus();typed.value='1.000';typed.dispatchEvent(new w.Event('input',{bubbles:true}));
 assert.deepEqual(listed(d),costOrder,'antes dos 250 ms nada muda');
 await new Promise(r=>setTimeout(r,300));
 assert.deepEqual(listed(d),['c1000.sp']);assert.equal(d.activeElement?.dataset.layoutNumber,'cost');assert.equal(d.activeElement.value,'1.000');
 // "Maior que" 1.000 e "Menor que" 1.000 (os exemplos do pedido, aqui na lista de teste).
 e.op('Maior que');assert.deepEqual(listed(d),['c1318.sp','c32380.sp']);assert.equal(e.link('cost').textContent,'Filtro ligado');
 e.op('Menor que');assert.deepEqual(listed(d),['c630.sp','c62999.sp','c500.sp','c0.sp','c63050.sp']);
 // Soma (E) com os outros filtros, a barra e a busca.
 onlyThese(e.dom,d,'tag',['.sp']);assert.deepEqual(listed(d),['c630.sp','c62999.sp','c500.sp','c0.sp','c63050.sp']);allOf(d,'tag');
 searchFor(e.dom,d,'630');assert.deepEqual(listed(d),['c630.sp','c63050.sp']);searchFor(e.dom,d,'');
 onlyThese(e.dom,d,'stock',['Zerado']);assert.deepEqual(listed(d),[]);allOf(d,'stock');
 // Apagar o valor: a lista inteira e o link volta a "Filtrar".
 e.number('cost','');assert.deepEqual(listed(d),costOrder);assert.equal(e.link('cost').textContent,'Filtrar');
 // A célula e o valor do custo não mudam; o filtro da Condição de venda continua o de antes.
 e.column('cost',true);assert.deepEqual(['c62999.sp','c0.sp','cnull.sp'].map(s=>e.text(s,'cost')),['630,00','0,00','—']);
 assert.deepEqual([...e.filter('special').querySelectorAll('span')].map(s=>s.textContent),['margem a partir de','%']);
 assert.equal(e.filter('special').querySelector('[data-layout-number=special]').maxLength,8);
 assert.equal(e.called('/api/produto-regras/lista').length,1,'sem chamada nova ao servidor');assert.equal(e.requests.length,0);
});

test('M-140: only a change of the filter goes back to page 1 and clears the selection; the choice stays on Atualizar and after the cadastro, and goes away on reload',async()=>{
 const more=Array.from({length:130},(_,i)=>lp(`m${String(i).padStart(3,'0')}.ra`,`Mala ${i}`,{position:100+i,cost_price:'10.0000'}));
 const e=await costPage(more),d=e.document;
 const page2=n=>{d.querySelector('[data-catalog-offset="100"]').click();assert.equal(e.pager(),`101–${n} de ${n}`);};
 page2(139);e.pick('c630.sp');assert.equal(barCount(d),'139 produtos · 1 selecionado');
 // Trocar a bolinha sem valor válido, ou digitar um inválido com o filtro desligado: nada muda.
 e.op('Maior que');assert.equal(e.pager(),'101–139 de 139');assert.equal(barCount(d),'139 produtos · 1 selecionado');
 e.number('cost','abc');assert.equal(e.pager(),'101–139 de 139');assert.equal(barCount(d),'139 produtos · 1 selecionado');assert.equal(e.link('cost').textContent,'Filtrar');
 // Valor válido: página 1 e seleção limpa.
 e.number('cost','630');assert.equal(e.pager(),'1–4 de 4');assert.equal(barCount(d),'4 produtos · 0 selecionados');
 // O mesmo valor lido escrito de outro jeito: nada muda.
 e.pick('c1000.sp');
 for(const same of ['630,00','630,0','R$ 630','630.00']){e.number('cost',same);assert.equal(barCount(d),'4 produtos · 1 selecionado',same);}
 // Trocar a bolinha com valor válido: muda o filtro.
 e.op('Menor que');assert.equal(e.pager(),'1–100 de 132');assert.equal(barCount(d),'132 produtos · 0 selecionados');
 // De válido para inválido (desliga o filtro): página 1 e seleção limpa.
 page2(132);e.pick('m000.ra');
 e.number('cost','1e3');assert.equal(e.pager(),'1–100 de 139');assert.equal(barCount(d),'139 produtos · 0 selecionados');assert.equal(e.link('cost').textContent,'Filtrar');
 // De inválido para inválido: nada.
 page2(139);e.pick('m000.ra');e.number('cost','-5');assert.equal(e.pager(),'101–139 de 139');assert.equal(barCount(d),'139 produtos · 1 selecionado');
 // Continua no Atualizar e na volta do cadastro (bolinha e valor).
 e.number('cost','1.000');assert.equal(e.pager(),'1–100 de 135');
 d.querySelector('#catalog-search [data-products-refresh]').click();await tick(10);
 assert.equal(e.pager(),'1–100 de 135');
 d.querySelector('[data-edit-product="m129.ra"]').click();await tick(8);d.getElementById('product-edit-cancel').click();await tick(8);
 assert.equal(e.pager(),'1–100 de 135');assert.ok(d.querySelector('[data-bar-menu=layout]').classList.contains('is-filtered'));
 d.body.click();assert.equal(d.querySelector('[data-bar-menu-box=layout]'),null);
 assert.equal(e.layout().querySelector('[data-layout-filter-box=cost]'),null,'o Layout reabre com os filtros recolhidos');assert.equal(e.link('cost').textContent,'Filtro ligado');
 assert.deepEqual(e.ops(),[['Igual a',false],['Maior que',false],['Menor que',true]]);assert.equal(e.filter('cost').querySelector('[data-layout-number=cost]').value,'1.000');
 // Recarregar: some (só na memória; o navegador guarda só as colunas).
 assert.equal(e.dom.window.localStorage.getItem('erp.produtos2.colunas'),null);
 const again=await costPage(more);
 assert.equal(again.pager(),'1–100 de 139');assert.equal(again.link('cost').textContent,'Filtrar');
 assert.deepEqual(again.ops(),[['Igual a',true],['Maior que',false],['Menor que',false]]);assert.equal(again.filter('cost').querySelector('[data-layout-number=cost]').value,'');
});

// M-142/M-143 (28/11/2026), a parte da lista: Modelo e Número como o cadastro (o que o DaVinci devolve
// em POST /lista, já com a escolha gravada), a cópia do ERP só sem resposta pelo produto; a Categoria de
// venda também no produto SEM linha (a guardada nele), na coluna e no filtro.
// M-210/M-212 (01/12/2026): a coluna é o "Modelo do certificado" — o DaVinci manda vazio sem certificado
// (nem o digitado nem o da linha) e a célula mostra "—".
test('M-142/M-143: the list shows Modelo, Número and Categoria de venda as the DaVinci answers — also without a line — and the ERP copy only without an answer',async()=>{
 const rows=[
  lp('z2813.mala','Mala Chanfrada M3 tamanho 24 - Prata AVULSO SALVADO',{position:5}),
  lp('dg115.ci','Uranyx A17 Pro Max 12.128 - Vermelho',{position:4,price_table:{department:'Celular',pricing_id:'L115',model:'USM003',certificate_number:'07197-26-18234'}}),
  lp('dg019.ra','Uranyx F105',{position:3,price_table:{department:'Celular',pricing_id:'L019',model:'F105',certificate_number:'00001-26-00001'}}),
  lp('m001.sp','Mala sem linha inativa',{position:2}),
  lp('x001.sp','Ignorado pelo DaVinci',{position:1,price_table:{department:'Celular',pricing_id:'LX',model:'DA-COPIA',certificate_number:'99999-26-99999'}}),
 ];
 const none={tem_linha:false,categoria_venda:null,categoria_venda_ativa:null,categoria_venda_origem:null,modelo:null,modelo_origem:null,certificado:null,certificado_numero:null,certificado_validade:null,condicao_nomes:[],condicao_resumo:'—'};
 const davinci={
  // Sem linha e sem certificado: o Modelo do certificado vazio (o digitado não aparece) e a categoria
  // guardada no produto (Contas Mala).
  'z2813.mala':{...none,categoria_venda:'mala despacho',categoria_venda_ativa:true,categoria_venda_origem:'produto'},
  // Com linha: o certificado escolhido no cadastro (outro que o da cópia do ERP, ainda não relida).
  'dg115.ci':{...none,tem_linha:true,modelo:'USM009',modelo_origem:'certificado',certificado:'Anatel',certificado_numero:'05555-26-00009',certificado_validade:'01/01/2029',categoria_venda:'Regular',categoria_venda_ativa:true,categoria_venda_origem:'linha'},
  // "nenhum" no cadastro: sem certificado (a cópia do ERP ainda tem): sem número e sem o modelo da linha.
  'dg019.ra':{...none,tem_linha:true,categoria_venda:'Regular',categoria_venda_ativa:true,categoria_venda_origem:'linha'},
  'm001.sp':{...none,categoria_venda:'Queima',categoria_venda_ativa:false,categoria_venda_origem:'produto'},
 };
 const e=await listPage({products:rows,categories:[],routes:{'/api/produto-regras/lista':body=>({body:{produtos:Object.fromEntries(body.produtos.filter(i=>davinci[i.sku]).map(i=>[i.sku,{sku_base:i.sku,...davinci[i.sku]}])),ignorados:['x001.sp'],pode_editar:true}})}}),d=e.document;
 e.column('model',true);e.column('number',true);e.column('sale_category',true);
 const cols=sku=>['model','number','sale_category'].map(k=>e.text(sku,k));
 assert.deepEqual(cols('z2813.mala'),['—','—','mala despacho'],'sem linha e sem certificado: "—" e a categoria guardada no produto');
 assert.deepEqual(cols('dg115.ci'),['USM009','05555-26-00009','Regular'],'o que o cadastro gravou, sem esperar a cópia do ERP');
 assert.deepEqual(cols('dg019.ra'),['—','—','Regular'],'"nenhum": sem número e sem modelo, mesmo com a cópia do ERP');
 assert.deepEqual(cols('m001.sp'),['—','—','Queima (inativa)']);
 assert.deepEqual(cols('x001.sp'),['DA-COPIA','99999-26-99999','—'],'sem resposta pelo produto: a cópia do ERP');
 // O filtro da Categoria de venda lê o mesmo texto da coluna.
 assert.deepEqual(e.values('sale_category'),[['mala despacho',true],['Queima (inativa)',true],['Regular',true],['(em branco)',true]]);
 e.only('sale_category',['mala despacho']);assert.deepEqual(listed(d),['z2813.mala']);
 e.only('sale_category',['Queima (inativa)']);assert.deepEqual(listed(d),['m001.sp']);
 e.all('sale_category');
 // Depois de gravar no cadastro (ou no Atualizar), a lista relê e mostra o novo.
 davinci['z2813.mala']={...davinci['z2813.mala'],modelo:'USM003',modelo_origem:'certificado',certificado:'Anatel',certificado_numero:'07197-26-18234',categoria_venda:null,categoria_venda_ativa:null,categoria_venda_origem:null};
 d.querySelector('#catalog-search [data-products-refresh]').click();await tick(10);
 assert.deepEqual(cols('z2813.mala'),['USM003','07197-26-18234','—'],'certificado escolhido; categoria apagada com a troca do centro');
});

test('M-138…M-140: the Excel file ignores the new Layout filters too (Fotos, Embalagem, Estoque from the Layout and Custo)',async()=>{
 const e=await excelPage(),d=e.document,before=(await e.download()).rows;
 d.querySelector('[data-bar-menu=layout]').click();
 const layout=()=>d.querySelector('[data-bar-menu-box=layout]');
 for(const key of ['cost','photo','stock'])if(!d.querySelector(`[data-layout-filter-box=${key}]`))layout().querySelector(`[data-layout-filter=${key}]`).click();
 e.change(d.querySelector('[data-layout-number=cost]'),'630');assert.deepEqual(listed(d),['dg019.ra']);
 e.change(d.querySelector('[data-layout-value=stock][value=P]'),false);assert.deepEqual(listed(d),[]);
 d.querySelector('[data-layout-filter-none=photo]').click();
 assert.deepEqual((await e.download()).rows,before,'o arquivo não muda');
});

// M-229 (02/12/2026): Certificado, Composição, Dimensões, DUIMP, Formato e Garantia como coluna e filtro do
// Layout (depois de Estoque, desmarcadas no começo) e "Filtrar" também no Produto modelo. Um DaVinci de
// mentira responde a /lista como o servidor da M-228 (garantia_meses, duimp_tem e as medidas do Anúncio);
// as medidas Real vêm do ERP (details, em texto: "20.000" = 20 cm). Códigos e nomes só daqui.
const m229Medidas=(c,l,a,p)=>({version:1,status:'active',...(c!==undefined?{length_cm:c}:{}),...(l!==undefined?{width_cm:l}:{}),...(a!==undefined?{height_cm:a}:{}),...(p!==undefined?{gross_weight_kg:p}:{})});
const m229Rows=()=>[
 lp('dg004.sp+a020.sp','Uranyx A17 + Fone',{kind:'kit',position:9,components:[{sku:'dg004.sp',quantity:'1'},{sku:'a020.sp',quantity:'1'}],details:m229Medidas('20.000','15.000','8.000','0.500')}),
 lp('dg004.ci','Uranyx A17',{position:8,details:m229Medidas('20.000','15.000','8.000')}),
 lp('b002.18','Mala Lisa M2 tamanho 18',{position:7,details:m229Medidas('45.500','30.000','0.000','2.125')}),
 lp('b010.12.24','Kit 2 Malas Listrada M10',{kind:'kit',position:6,components:[{sku:'b010.12',quantity:'1'},{sku:'b010.24',quantity:'1'}]}),
 lp('b003.12.24','Kit 2 Malas Clássica M5',{kind:'kit',position:5,components:[{sku:'b003.12',quantity:'1'},{sku:'b003.24',quantity:'1'}],details:m229Medidas('12.340')}),
 lp('z2824','Peça avulsa',{position:4}),
 lp('x.serv','Conserto',{kind:'service',position:3,balances:[]}),
 lp('z9999','Sem resposta do DaVinci',{position:2,details:m229Medidas('10.000','10.000','10.000','1.000')}),
];
const m229Order=['dg004.sp+a020.sp','dg004.ci','b002.18','b010.12.24','b003.12.24','z2824','x.serv','z9999'];
const m229Novas=['certificado','composicao','dimensoes','duimp','formato','garantia'];
const m229Vazio={certificado:null,composicao:null,produto_modelo:null,duimp_tem:false,garantia_meses:null,comprimento_anuncio_cm:null,largura_anuncio_cm:null,altura_anuncio_cm:null,peso_anuncio_kg:null,condicao_nomes:[]};
// O z9999 não vem na resposta (o DaVinci não respondeu por ele); o b010 com duimp_tem null (a herdada não
// pôde ser lida); o b002 com garantia 0 e o Anúncio em parte.
const m229Davinci=()=>({
 'dg004.sp+a020.sp':{...m229Vazio,certificado:'Anatel',composicao:'Kit 7',duimp_tem:true,garantia_meses:12,comprimento_anuncio_cm:22,largura_anuncio_cm:16,altura_anuncio_cm:9,peso_anuncio_kg:0.6},
 'dg004.ci':{...m229Vazio,certificado:'Isento',garantia_meses:3},
 'b002.18':{...m229Vazio,produto_modelo:'M2 Lisa',garantia_meses:0,comprimento_anuncio_cm:46,largura_anuncio_cm:31,peso_anuncio_kg:2.2},
 'b010.12.24':{...m229Vazio,composicao:'Kit 10',produto_modelo:'M10 Listrada',duimp_tem:null},
 'b003.12.24':{...m229Vazio,certificado:'Inmetro',composicao:'Kit 2',produto_modelo:'M5 Clássica',garantia_meses:1},
 'z2824':{...m229Vazio,produto_modelo:'M1 Listrada'},
 'x.serv':{...m229Vazio},
});
async function m229Page({status=200,davinci=m229Davinci(),products=m229Rows(),saved}={}){
 const e=await listPage({products,categories:[],
  routes:{'/api/produto-regras/lista':body=>status!==200?{status,body:{detail:{code:'sem_permissao',message:'Sem permissão.'}}}:{body:{produtos:Object.fromEntries(body.produtos.filter(i=>davinci[i.sku]).map(i=>[i.sku,{sku_base:i.sku,...davinci[i.sku]}])),ignorados:body.produtos.filter(i=>!davinci[i.sku]).map(i=>i.sku),pode_editar:true}}},
  beforeOpen:win=>{if(saved)win.localStorage.setItem('erp.produtos2.colunas',saved);}});
 e.davinci=davinci;
 e.radios=(key,name)=>[...e.filter(key).querySelectorAll(`input[type=radio]${name?`[name="${name}"]`:''}`)].map(i=>[i.closest('label').textContent,i.checked]);
 e.garantia=()=>e.filter('garantia').querySelector('[data-layout-range=garantia]');
 e.sem=()=>e.filter('garantia').querySelector('[data-layout-garantia-sem]');
 e.gOp=label=>{const i=[...e.filter('garantia').querySelectorAll('[data-layout-garantia-op]')].find(i=>i.closest('label').textContent===label);assert.ok(i,label);e.change(i,true);};
 e.medida=k=>e.filter('dimensoes').querySelector(`[data-layout-range="${k}"]`);
 e.mOp=(k,label)=>{const i=[...e.filter('dimensoes').querySelectorAll(`[data-layout-medida-op="${k}"]`)].find(i=>i.closest('label').textContent===label);assert.ok(i,`${k}: ${label}`);i.click();};
 e.mOps=k=>[...e.filter('dimensoes').querySelectorAll(`[data-layout-medida-op="${k}"]`)].map(i=>[i.closest('label').textContent,i.checked]);
 e.base=label=>{const i=[...e.filter('dimensoes').querySelectorAll('[data-layout-medidas-base]')].find(i=>i.closest('label').textContent===label);assert.ok(i,label);e.change(i,true);};
 return e;
}

test('M-229: Certificado, Composição, Dimensões, DUIMP, Formato and Garantia — last in the Layout (A–Z after Estoque), off at first also for a saved choice, and the cells as the request says',async()=>{
 const e=await m229Page(),d=e.document;
 assert.deepEqual(e.heads(),['','Descrição','Condição','Produto modelo','Cor','Código','Modelo do certificado','Custo','Estoque'],'desmarcadas no começo');
 const linhas=[...e.layout().querySelectorAll('[data-layout-row]')];
 assert.deepEqual(linhas.slice(-7).map(r=>[r.dataset.layoutRow,r.querySelector('label').textContent,r.querySelector('[data-layout-column]').checked,r.querySelector('[data-layout-filter]')?.textContent]),[
  ['stock','Estoque',true,'Filtrar'],['certificado','Certificado',false,'Filtrar'],['composicao','Composição',false,'Filtrar'],['dimensoes','Dimensões',false,'Filtrar'],['duimp','DUIMP',false,'Filtrar'],['formato','Formato',false,'Filtrar'],['garantia','Garantia',false,'Filtrar']]);
 // Quem já guardou a escolha (sem as chaves novas, mesmo com tudo ligado): também desmarcadas.
 const antes=JSON.stringify(Object.fromEntries(['condicao','produto_modelo','cor','code','model','number','category','sale_category','tag','cost_center','special','cost','photo','packaging','stock'].map(k=>[k,true])));
 const guardou=await m229Page({saved:antes});
 assert.deepEqual(guardou.heads().slice(-3),['Fotos','Embalagem','Estoque']);
 assert.ok(m229Novas.every(k=>!guardou.layout().querySelector(`[data-layout-column="${k}"]`).checked));
 assert.equal(guardou.dom.window.localStorage.getItem('erp.produtos2.colunas'),antes,'nada gravado sem mexer no Layout');
 // Ligadas: no fim da tabela, nessa ordem, centralizadas, com as larguras do pedido.
 for(const k of m229Novas)e.column(k,true);
 assert.deepEqual(e.heads().slice(-6),['Certificado','Composição','Dimensões','DUIMP','Formato','Garantia']);
 assert.deepEqual([...d.querySelectorAll('.product-list col')].map(c=>c.className).slice(-6),m229Novas.map(k=>'p2-col-'+k));
 assert.equal(d.querySelector('.product-list table.p2-list').style.minWidth,`${32+280+[110,130,90,130,156,110,110].reduce((a,b)=>a+b,0)+[110,110,190,80,100,100].reduce((a,b)=>a+b,0)}px`);
 const novas=sku=>m229Novas.map(k=>e.text(sku,k));
 // O exemplo do pedido: dg004.sp+a020.sp — Anatel | Kit 7 | 20 × 15 × 8 cm · 0,5 kg | Sim | Composto | 12 meses.
 assert.deepEqual(novas('dg004.sp+a020.sp'),['Anatel','Kit 7','20 × 15 × 8 cm · 0,5 kg','Sim','Composto','12 meses']);
 assert.deepEqual(novas('dg004.ci'),['Isento','—','20 × 15 × 8 cm','Não','Simples','3 meses'],'sem peso, sem o kg');
 assert.deepEqual(novas('b002.18'),['—','—','45,5 × 30 × — cm · 2,125 kg','Não','Simples','—'],'cm até 1 casa, kg até 3; medida zero = "—"; garantia 0 = "—"');
 assert.deepEqual(novas('b010.12.24'),['—','Kit 10','—','—','Composto','—'],'duimp_tem null: a DUIMP vazia ("—"), nunca "Não"');
 assert.deepEqual(novas('b003.12.24'),['Inmetro','Kit 2','12,3 × — × — cm','Não','Composto','1 mês']);
 assert.deepEqual(novas('x.serv'),['—','—','—','Não','—','—'],'serviço: Formato "—"');
 assert.deepEqual(novas('z9999'),['—','—','10 × 10 × 10 cm · 1 kg','—','Simples','—'],'sem resposta do DaVinci: "—", menos Dimensões (a Real) e Formato');
 for(const k of m229Novas){const td=e.cell('dg004.sp+a020.sp',k);assert.ok(td.classList.contains('p2-num'),k);assert.equal(td.querySelector('*'),null,'só o texto');}
 assert.ok(m229Novas.every(k=>d.querySelector(`.product-list thead th[data-column=${k}]`).classList.contains('p2-num')));
 assert.equal(e.cell('dg004.sp+a020.sp','dimensoes').title,'20 × 15 × 8 cm · 0,5 kg','o texto inteiro na dica, se cortar');
 assert.equal(e.cell('z9999','certificado').hasAttribute('title'),false);
 // Sem permissão para a lista do DaVinci: só Dimensões e Formato (do ERP).
 const f=await m229Page({status:403});
 for(const k of m229Novas)f.column(k,true);
 assert.deepEqual(m229Novas.map(k=>f.text('dg004.sp+a020.sp',k)),['—','—','20 × 15 × 8 cm · 0,5 kg','—','Composto','—']);
 assert.doesNotMatch(f.document.getElementById('notice').textContent||'',/permiss/i,'sem aviso: só as células vazias');
 // Nada é gravado; a lista do DaVinci é a mesma chamada de sempre (nada por produto).
 assert.equal(e.called('/api/produto-regras/lista').length,1);assert.equal(e.requests.length,0);
});

test('M-229: Filtrar on Certificado (Isento is Sim), DUIMP and Formato — fixed boxes Sim/Não and Composto/Simples, "(em branco)" only for who has no answer, the service only with both checked',async()=>{
 const e=await m229Page(),d=e.document;
 assert.deepEqual(e.values('certificado'),[['Sim',true],['Não',true],['(em branco)',true]]);
 assert.equal(e.filter('certificado').getAttribute('aria-label'),'Filtrar Certificado');
 assert.equal(e.filter('certificado').previousElementSibling.dataset.layoutRow,'certificado','logo abaixo da linha');
 assert.deepEqual([...e.filter('certificado').querySelectorAll('.catalog-bar-menu-head button')].map(b=>b.textContent),['Marcar todas','Limpar']);
 e.only('certificado',['Sim']);assert.deepEqual(listed(d),['dg004.sp+a020.sp','dg004.ci','b003.12.24'],'Anatel, Isento e Inmetro');
 assert.equal(e.link('certificado').textContent,'Filtro ligado');assert.ok(d.querySelector('[data-bar-menu=layout]').classList.contains('is-filtered'));
 assert.equal(e.heads().includes('Certificado'),false,'vale com a coluna escondida');
 e.only('certificado',['Não']);assert.deepEqual(listed(d),['b002.18','b010.12.24','z2824','x.serv']);
 e.only('certificado',['(em branco)']);assert.deepEqual(listed(d),['z9999'],'sem resposta: nunca "Não"');
 e.all('certificado');assert.equal(e.link('certificado').textContent,'Filtrar');
 assert.deepEqual(e.values('duimp'),[['Sim',true],['Não',true],['(em branco)',true]]);
 e.only('duimp',['Sim']);assert.deepEqual(listed(d),['dg004.sp+a020.sp']);
 e.only('duimp',['Não']);assert.deepEqual(listed(d),['dg004.ci','b002.18','b003.12.24','z2824','x.serv']);
 e.only('duimp',['(em branco)']);assert.deepEqual(listed(d),['b010.12.24','z9999'],'duimp_tem null e sem resposta');
 e.all('duimp');
 assert.deepEqual(e.values('formato'),[['Composto',true],['Simples',true]],'sem "(em branco)": o Formato é do ERP');
 e.only('formato',['Composto']);assert.deepEqual(listed(d),['dg004.sp+a020.sp','b010.12.24','b003.12.24']);
 e.only('formato',['Simples']);assert.deepEqual(listed(d),['dg004.ci','b002.18','z2824','z9999'],'o serviço não é Simples');
 e.only('formato',['Composto','Simples']);assert.deepEqual(listed(d),m229Order,'com as duas marcadas, o serviço aparece');assert.equal(e.link('formato').textContent,'Filtrar');
 e.only('formato',[]);assert.deepEqual(listed(d),[],'nada marcado: nenhum produto');e.all('formato');
 // Soma (E) com os outros filtros, a barra e a busca.
 e.only('certificado',['Não']);e.only('duimp',['Não']);assert.deepEqual(listed(d),['b002.18','z2824','x.serv']);
 searchFor(e.dom,d,'Mala');assert.deepEqual(listed(d),['b002.18']);searchFor(e.dom,d,'');
 onlyThese(e.dom,d,'stock',['Zerado']);assert.deepEqual(listed(d),['x.serv']);allOf(d,'stock');
 e.all('certificado');e.all('duimp');assert.deepEqual(listed(d),m229Order);
 assert.ok(!d.querySelector('[data-bar-menu=layout]').classList.contains('is-filtered'));
 // Sem permissão (403): todos em "(em branco)" — ninguém vira "Não".
 const f=await m229Page({status:403});
 assert.deepEqual(f.values('certificado'),[['Sim',true],['Não',true],['(em branco)',true]]);
 f.only('certificado',['Sim','Não']);assert.deepEqual(listed(f.document),[]);
 f.only('certificado',['(em branco)']);assert.deepEqual(listed(f.document),m229Order);
 assert.deepEqual(f.values('duimp'),[['Sim',true],['Não',true],['(em branco)',true]]);
 assert.deepEqual(f.values('composicao'),[['(em branco)',true]]);
 assert.deepEqual(f.values('formato'),[['Composto',true],['Simples',true]]);
 // Com resposta de todos: sem "(em branco)" nas fixas.
 const davinci=m229Davinci();davinci.z9999={...m229Vazio};delete davinci['x.serv'];
 const g=await m229Page({davinci,products:m229Rows().filter(p=>p.sku!=='x.serv')});
 assert.deepEqual(g.values('certificado'),[['Sim',true],['Não',true]]);
});

test('M-229: Filtrar on Composição and Produto modelo — the names in use, A–Z with the number in order, "(em branco)"; "Buscar modelo..." only hides names (case and accent ignored), Marcar todas / Limpar for all',async()=>{
 const e=await m229Page(),d=e.document;
 assert.deepEqual(e.values('composicao'),[['Kit 2',true],['Kit 7',true],['Kit 10',true],['(em branco)',true]],'Kit 10 depois do Kit 7');
 e.only('composicao',['Kit 10']);assert.deepEqual(listed(d),['b010.12.24']);
 e.only('composicao',['(em branco)']);assert.deepEqual(listed(d),['dg004.ci','b002.18','z2824','x.serv','z9999']);
 e.all('composicao');assert.equal(e.link('composicao').textContent,'Filtrar');
 // Produto modelo: a coluna de antes ganha o "Filtrar", com os nomes em uso.
 const box=e.filter('produto_modelo');
 assert.equal(box.previousElementSibling.dataset.layoutRow,'produto_modelo');assert.equal(box.getAttribute('aria-label'),'Filtrar Produto modelo');
 assert.deepEqual(e.values('produto_modelo'),[['M1 Listrada',true],['M2 Lisa',true],['M5 Clássica',true],['M10 Listrada',true],['(em branco)',true]]);
 // A busca no alto, antes do "Marcar todas · Limpar"; só no Produto modelo.
 const busca=box.querySelector('[data-layout-busca=produto_modelo]');
 assert.equal(busca.placeholder,'Buscar modelo...');assert.ok(busca.closest('label.lst-menu-search').nextElementSibling.matches('.catalog-bar-menu-head'));
 assert.equal(busca.closest('label').querySelectorAll('svg').length,1,'a lupa');
 assert.equal(e.filter('composicao').querySelector('[data-layout-busca]'),null);
 const visiveis=()=>[...e.filter('produto_modelo').querySelectorAll('[data-layout-value]')].filter(i=>!i.closest('label').hidden).map(i=>i.closest('label').textContent);
 const digitar=text=>{const i=e.filter('produto_modelo').querySelector('[data-layout-busca]');i.focus();i.value=text;i.dispatchEvent(new e.dom.window.Event('input',{bubbles:true}));};
 e.change(e.filter('produto_modelo').querySelector('[data-layout-value=produto_modelo][value="M2 Lisa"]'),false);
 const semM2=m229Order.filter(s=>s!=='b002.18');
 assert.deepEqual(listed(d),semM2);assert.equal(e.link('produto_modelo').textContent,'Filtro ligado');
 digitar('LISTRADA');
 assert.deepEqual(visiveis(),['M1 Listrada','M10 Listrada','(em branco)'],'sem diferenciar maiúscula; o "(em branco)" fica');
 assert.equal(d.activeElement?.dataset.layoutBusca,'produto_modelo','o cursor fica na busca');
 assert.deepEqual(listed(d),semM2,'buscar não muda as marcas nem a lista');
 assert.deepEqual(e.values('produto_modelo').map(v=>v[1]),[true,false,true,true,true]);
 digitar('classica');assert.deepEqual(visiveis(),['M5 Clássica','(em branco)'],'sem diferenciar acento');
 // "Limpar" e "Marcar todas" valem para todos, também os escondidos; a busca continua depois do desenho.
 e.filter('produto_modelo').querySelector('[data-layout-filter-none=produto_modelo]').click();
 assert.deepEqual(e.values('produto_modelo').map(v=>v[1]),[false,false,false,false,false]);assert.deepEqual(listed(d),[]);
 assert.equal(e.filter('produto_modelo').querySelector('[data-layout-busca]').value,'classica');assert.deepEqual(visiveis(),['M5 Clássica','(em branco)']);
 e.change(e.filter('produto_modelo').querySelector('[data-layout-value=produto_modelo][value="M5 Clássica"]'),true);
 assert.deepEqual(listed(d),['b003.12.24']);
 e.filter('produto_modelo').querySelector('[data-layout-filter-all=produto_modelo]').click();
 assert.deepEqual(listed(d),m229Order);assert.equal(e.link('produto_modelo').textContent,'Filtrar');
 assert.deepEqual(e.values('produto_modelo').map(v=>v[1]),[true,true,true,true,true]);
 // Fechar e abrir o Layout: a busca volta vazia, com todos os nomes.
 d.body.click();assert.equal(e.filter('produto_modelo').querySelector('[data-layout-busca]').value,'');assert.equal(visiveis().length,5);
 // A coluna continua a de antes (o nome ou "—").
 assert.equal(e.text('b002.18','produto_modelo'),'M2 Lisa');assert.equal(e.text('dg004.ci','produto_modelo'),'—');
});

test('M-229: Filtrar on Garantia — "Maior que" (marked) / "Menor que" months without the equal nor empty or zero, "Sem garantia" = 0, empty or no line, never who has no answer',async()=>{
 const e=await m229Page(),d=e.document,w=e.dom.window;
 const box=e.filter('garantia');
 assert.equal(box.getAttribute('aria-label'),'Filtrar Garantia');
 // Bolinhas lado a lado ("Maior que" já marcada); embaixo, o campo e "meses"; embaixo, "Sem garantia".
 const ops=box.querySelector('.p2-layout-ops.p2-layout-lado');
 assert.deepEqual(e.radios('garantia'),[['Maior que',true],['Menor que',false]]);
 assert.ok([...ops.querySelectorAll('input')].every(i=>i.type==='radio'&&i.name==='p2-layout-garantia'));
 assert.deepEqual([...ops.nextElementSibling.children].map(c=>[c.tagName,c.textContent]),[['INPUT',''],['SPAN','meses']]);
 assert.ok(ops.nextElementSibling.nextElementSibling.contains(e.sem()));
 assert.equal(e.sem().closest('label').textContent,'Sem garantia');assert.equal(e.sem().checked,false);assert.equal(e.sem().type,'checkbox');
 assert.equal(e.garantia().getAttribute('inputmode'),'decimal');
 assert.equal(e.link('garantia').textContent,'Filtrar','sem número, sem filtro');
 // Maior que 3: só o 12 (o 3 não entra: sem o igual).
 e.change(e.garantia(),'3');assert.deepEqual(listed(d),['dg004.sp+a020.sp']);
 assert.equal(e.link('garantia').textContent,'Filtro ligado');assert.ok(d.querySelector('[data-bar-menu=layout]').classList.contains('is-filtered'));
 assert.equal(e.heads().includes('Garantia'),false,'vale com a coluna escondida');
 // Menor que 12: sem o 0, sem a vazia e sem quem não tem resposta.
 e.change(e.garantia(),'12');e.gOp('Menor que');assert.deepEqual(listed(d),['dg004.ci','b003.12.24']);
 assert.deepEqual(e.radios('garantia'),[['Maior que',false],['Menor que',true]]);
 e.change(e.garantia(),'12,5');assert.deepEqual(listed(d),['dg004.sp+a020.sp','dg004.ci','b003.12.24'],'vírgula = decimal');
 e.change(e.garantia(),'1.000');assert.deepEqual(listed(d),[],'o ponto é decimal (1), nunca milhar; menor que 1 sem o 0: ninguém');
 e.gOp('Maior que');assert.deepEqual(listed(d),['dg004.sp+a020.sp','dg004.ci'],'maior que 1');
 // Sem garantia: 0, vazia ou sem linha; desmarca as bolinhas e esvazia o campo.
 e.change(e.sem(),true);
 assert.deepEqual(listed(d),['b002.18','b010.12.24','z2824','x.serv'],'sem resposta (z9999) não é "Sem garantia"');
 assert.deepEqual(e.radios('garantia'),[['Maior que',false],['Menor que',false]]);assert.equal(e.garantia().value,'');assert.equal(e.sem().checked,true);
 assert.equal(e.link('garantia').textContent,'Filtro ligado');
 // Mexer no campo desmarca a caixinha e, sem bolinha, marca "Maior que".
 e.change(e.garantia(),'2');
 assert.equal(e.sem().checked,false);assert.deepEqual(e.radios('garantia'),[['Maior que',true],['Menor que',false]]);
 assert.deepEqual(listed(d),['dg004.sp+a020.sp','dg004.ci']);
 // Mexer na bolinha também desmarca (sem número: sem filtro).
 e.change(e.sem(),true);e.gOp('Menor que');
 assert.equal(e.sem().checked,false);assert.deepEqual(listed(d),m229Order);assert.equal(e.link('garantia').textContent,'Filtrar');
 // Desmarcar "Sem garantia" volta ao começo ("Maior que", campo vazio).
 e.change(e.sem(),true);e.change(e.sem(),false);
 assert.deepEqual(e.radios('garantia'),[['Maior que',true],['Menor que',false]]);assert.equal(e.garantia().value,'');assert.deepEqual(listed(d),m229Order);
 // Vazio, letra ou negativo: sem filtro e sem mensagem.
 const aviso=d.getElementById('notice').textContent;
 for(const typed of ['abc','-3','1e2','12,,5','']){e.change(e.garantia(),typed);assert.deepEqual(listed(d),m229Order,`"${typed}"`);assert.equal(e.link('garantia').textContent,'Filtrar',typed);}
 assert.equal(d.getElementById('notice').textContent,aviso,'nenhuma mensagem');
 // Digitando: vale 250 ms depois da última tecla, e o cursor fica no campo.
 const typed=e.garantia();typed.focus();typed.value='11';typed.dispatchEvent(new w.Event('input',{bubbles:true}));
 assert.deepEqual(listed(d),m229Order,'antes dos 250 ms nada muda');
 await new Promise(r=>setTimeout(r,300));
 assert.deepEqual(listed(d),['dg004.sp+a020.sp']);assert.equal(d.activeElement?.dataset.layoutRange,'garantia');assert.equal(d.activeElement.value,'11');
 // Soma (E) com os outros filtros.
 e.only('certificado',['Não']);assert.deepEqual(listed(d),[]);e.all('certificado');
 // Sem resposta (403): ninguém passa em Garantia, nem em "Sem garantia".
 const f=await m229Page({status:403});
 f.change(f.sem(),true);assert.deepEqual(listed(f.document),[]);
 f.change(f.sem(),false);f.change(f.garantia(),'0');assert.deepEqual(listed(f.document),[]);
 f.change(f.garantia(),'');assert.deepEqual(listed(f.document),m229Order);
});

test('M-229: Filtrar on Dimensões — Real (marked) or Anúncio; Comprimento, Largura, Altura and Peso with Maior que / Menor que / Sem preenchimento (click again unmarks), all together',async()=>{
 const e=await m229Page(),d=e.document;
 const box=e.filter('dimensoes');
 assert.equal(box.getAttribute('aria-label'),'Filtrar Dimensões');
 assert.deepEqual(e.radios('dimensoes','p2-layout-medidas'),[['Real',true],['Anúncio',false]]);
 // Cada medida: o nome, o campo à direita e, embaixo, as três bolinhas, nenhuma marcada.
 assert.deepEqual([...box.querySelectorAll('[data-layout-medida]')].map(m=>[m.dataset.layoutMedida,m.querySelector('label.p2-layout-number span').textContent]),[['comprimento','Comprimento (cm)'],['largura','Largura (cm)'],['altura','Altura (cm)'],['peso','Peso (kg)']]);
 for(const k of ['comprimento','largura','altura','peso']){
  const label=box.querySelector(`[data-layout-medida="${k}"] label.p2-layout-number`);
  assert.deepEqual([...label.children].map(c=>c.tagName),['SPAN','INPUT'],'o campo à direita do nome');
  assert.ok(label.nextElementSibling.matches('.p2-layout-ops.p2-layout-lado'));
  assert.deepEqual(e.mOps(k),[['Maior que',false],['Menor que',false],['Sem preenchimento',false]]);
  assert.equal(e.medida(k).disabled,false);
 }
 assert.equal(e.link('dimensoes').textContent,'Filtrar');
 // Digitar sem bolinha marca "Maior que": Comprimento > 20 (o 20 não entra; vazio e zero também não).
 e.change(e.medida('comprimento'),'20');
 assert.deepEqual(e.mOps('comprimento'),[['Maior que',true],['Menor que',false],['Sem preenchimento',false]]);
 assert.deepEqual(listed(d),['b002.18']);assert.equal(e.link('dimensoes').textContent,'Filtro ligado');
 assert.ok(d.querySelector('[data-bar-menu=layout]').classList.contains('is-filtered'));
 assert.equal(e.heads().includes('Dimensões'),false,'vale com a coluna escondida');
 e.mOp('comprimento','Menor que');assert.deepEqual(listed(d),['b003.12.24','z9999'],'menor que 20, sem os vazios');
 // Clicar de novo na marcada desmarca: a medida sai do filtro (o número fica no campo).
 e.mOp('comprimento','Menor que');
 assert.deepEqual(e.mOps('comprimento'),[['Maior que',false],['Menor que',false],['Sem preenchimento',false]]);
 assert.deepEqual(listed(d),m229Order);assert.equal(e.link('dimensoes').textContent,'Filtrar');assert.equal(e.medida('comprimento').value,'20');
 // Sem preenchimento: vazia ou zero; esvazia e trava o campo.
 e.change(e.medida('altura'),'5');e.mOp('altura','Sem preenchimento');
 assert.equal(e.medida('altura').disabled,true);assert.equal(e.medida('altura').value,'');
 assert.deepEqual(listed(d),['b002.18','b010.12.24','b003.12.24','z2824','x.serv'],'altura zero ou vazia');
 // As medidas valem juntas (E).
 e.mOp('comprimento','Maior que');assert.deepEqual(listed(d),['b002.18']);
 e.change(e.medida('comprimento'),'10');assert.deepEqual(listed(d),['b002.18','b003.12.24']);
 // Clicar de novo em "Sem preenchimento" destrava o campo.
 e.mOp('altura','Sem preenchimento');assert.equal(e.medida('altura').disabled,false);
 assert.deepEqual(listed(d),['dg004.sp+a020.sp','dg004.ci','b002.18','b003.12.24'],'só Comprimento > 10');
 // Peso menor que 1 junto: só o kit (0,5 kg); o dg004.ci não tem peso.
 e.mOp('peso','Menor que');assert.deepEqual(listed(d),['dg004.sp+a020.sp','dg004.ci','b002.18','b003.12.24'],'bolinha sem número: nada muda');
 e.change(e.medida('peso'),'1');assert.deepEqual(listed(d),['dg004.sp+a020.sp']);
 // Anúncio: as medidas do DaVinci (quem não tem resposta não passa).
 e.base('Anúncio');
 assert.deepEqual(e.radios('dimensoes','p2-layout-medidas'),[['Real',false],['Anúncio',true]]);
 assert.deepEqual(listed(d),['dg004.sp+a020.sp'],'Anúncio: 22 cm e 0,6 kg');
 e.mOp('peso','Menor que');assert.deepEqual(listed(d),['dg004.sp+a020.sp','b002.18'],'Comprimento do anúncio > 10');
 e.mOp('altura','Sem preenchimento');assert.deepEqual(listed(d),['b002.18'],'e a altura do anúncio vazia');
 e.mOp('comprimento','Maior que');
 assert.deepEqual(listed(d),['dg004.ci','b002.18','b010.12.24','b003.12.24','z2824','x.serv'],'só a altura do anúncio vazia: sem o z9999, que não tem resposta');
 e.base('Real');assert.deepEqual(listed(d),['b002.18','b010.12.24','b003.12.24','z2824','x.serv']);
 e.mOp('altura','Sem preenchimento');assert.deepEqual(listed(d),m229Order);
 // Valor inválido (letra, negativo, vazio): sem filtro e sem mensagem; o ponto é decimal.
 const aviso=d.getElementById('notice').textContent;
 for(const typed of ['abc','-5','2,,5','']){e.change(e.medida('largura'),typed);assert.deepEqual(listed(d),m229Order,`"${typed}"`);assert.equal(e.link('dimensoes').textContent,'Filtrar',typed);}
 assert.equal(d.getElementById('notice').textContent,aviso,'nenhuma mensagem');
 e.change(e.medida('largura'),'15.5');assert.deepEqual(listed(d),['b002.18']);
 e.change(e.medida('largura'),'1.000');assert.deepEqual(listed(d),['dg004.sp+a020.sp','dg004.ci','b002.18','z9999'],'1.000 = 1, nunca mil');
 // Soma com os outros filtros: + Formato Composto.
 e.only('formato',['Composto']);assert.deepEqual(listed(d),['dg004.sp+a020.sp']);e.all('formato');
 // Sem resposta (403): o Anúncio não passa ninguém (nem "Sem preenchimento"); a Real continua.
 const f=await m229Page({status:403});
 f.change(f.medida('largura'),'1');assert.deepEqual(listed(f.document),['dg004.sp+a020.sp','dg004.ci','b002.18','z9999']);
 f.base('Anúncio');assert.deepEqual(listed(f.document),[]);
 f.change(f.medida('largura'),'');f.mOp('largura','Sem preenchimento');assert.deepEqual(listed(f.document),[]);
 f.base('Real');assert.deepEqual(listed(f.document),['b010.12.24','b003.12.24','z2824','x.serv'],'a Real é do ERP');
});

test('M-229: the new filters work like the Custo — page 1 and selection cleared only when the filter changes, kept on Atualizar and after the cadastro, only in memory; a redraw keeps the text, the focus and the scroll',async()=>{
 const more=Array.from({length:130},(_,i)=>lp(`m${String(i).padStart(3,'0')}.ra`,`Mala ${i}`,{position:100+i}));
 const e=await m229Page({products:[...m229Rows(),...more]}),d=e.document,w=e.dom.window;
 const page2=n=>{d.querySelector('[data-catalog-offset="100"]').click();assert.equal(e.pager(),`101–${n} de ${n}`);};
 page2(138);e.pick('m000.ra');assert.equal(barCount(d),'138 produtos · 1 selecionado');
 // Bolinha sem número (marcar e desmarcar) e Real/Anúncio sem medida: nada muda.
 e.gOp('Menor que');e.base('Anúncio');e.base('Real');e.mOp('peso','Maior que');e.mOp('peso','Maior que');
 assert.equal(e.pager(),'101–138 de 138');assert.equal(barCount(d),'138 produtos · 1 selecionado');
 e.change(e.garantia(),'12');assert.equal(e.pager(),'1–2 de 2');assert.equal(barCount(d),'2 produtos · 0 selecionados');
 // O mesmo número escrito de outro jeito: nada.
 e.pick('dg004.ci');e.change(e.garantia(),'12,0');assert.equal(barCount(d),'2 produtos · 1 selecionado');
 // Continua no Atualizar e na volta do cadastro.
 d.querySelector('#catalog-search [data-products-refresh]').click();await tick(10);
 assert.equal(e.pager(),'1–2 de 2');
 d.querySelector('[data-edit-product="dg004.ci"]').click();await tick(8);d.getElementById('product-edit-cancel').click();await tick(8);
 assert.equal(e.pager(),'1–2 de 2');assert.ok(d.querySelector('[data-bar-menu=layout]').classList.contains('is-filtered'));
 assert.equal(e.layout().querySelector('[data-layout-filter-box=garantia]'),null,'o Layout reabre com os filtros recolhidos');
 assert.equal(e.link('garantia').textContent,'Filtro ligado');
 assert.deepEqual(e.radios('garantia'),[['Maior que',false],['Menor que',true]]);assert.equal(e.garantia().value,'12,0');
 // Só na memória: o navegador guarda só as colunas; recarregar zera.
 assert.equal(w.localStorage.getItem('erp.produtos2.colunas'),null);
 const again=await m229Page({products:[...m229Rows(),...more]}),dd=again.document,ww=again.dom.window;
 assert.equal(again.pager(),'1–100 de 138');assert.equal(again.link('garantia').textContent,'Filtrar');
 assert.deepEqual(again.radios('garantia'),[['Maior que',true],['Menor que',false]]);
 // Redesenho (um filtro, uma coluna): o menu e a lista de caixinhas não voltam ao topo, o texto e o foco ficam.
 Object.defineProperty(ww.HTMLElement.prototype,'scrollTop',{configurable:true,get(){return this._topo||0;},set(v){this._topo=v;}});
 again.filter('produto_modelo');again.filter('dimensoes');
 const menu=()=>dd.querySelector('[data-bar-menu-box=layout]'),valores=()=>dd.querySelector('[data-layout-filter-box=produto_modelo] .p2-layout-values');
 menu().scrollTop=180;valores().scrollTop=40;
 const antes=menu();again.change(again.medida('peso'),'0,5');
 assert.notEqual(menu(),antes,'o menu foi desenhado de novo');
 assert.equal(menu().scrollTop,180,'o menu não volta ao topo');assert.equal(valores().scrollTop,40);
 assert.equal(again.medida('peso').value,'0,5');assert.equal(dd.activeElement?.dataset.layoutRange,'peso');
 again.column('dimensoes',true);assert.equal(menu().scrollTop,180,'ligar uma coluna também não');
 menu().scrollTop=0;again.column('dimensoes',false);assert.equal(menu().scrollTop,0);
});

test('M-229: what the cadastro saves shows when coming back — the list reads the DaVinci again and the new columns and filters follow',async()=>{
 const e=await m229Page(),d=e.document;
 e.column('composicao',true);
 e.only('composicao',['Kit 7']);assert.deepEqual(listed(d),['dg004.sp+a020.sp']);
 d.body.click();
 // O cadastro grava (aqui, a Cor; a Composição e o Produto modelo gravam pelo mesmo caminho e marcam a mesma
 // releitura: product-details.js p2ChoosePorCentro) e, no DaVinci, o produto já tem a composição e o modelo novos.
 d.querySelector('[data-edit-product="dg004.sp+a020.sp"]').click();await tick(8);
 d.querySelector('[data-campo=cor] [data-p2-menu]').click();await tick(8);
 [...d.querySelectorAll('[data-campo=cor] [data-p2-menu-opcao]')].find(i=>i.closest('label').textContent==='Vermelho').click();await tick(10);
 Object.assign(e.davinci['dg004.ci'],{composicao:'Kit 7',produto_modelo:'M1 Listrada',comprimento_anuncio_cm:30});
 d.getElementById('product-edit-cancel').click();await tick(10);
 assert.equal(e.called('/api/produto-regras/lista').length,2,'voltou do cadastro que gravou: a lista relê');
 assert.deepEqual(listed(d),['dg004.sp+a020.sp','dg004.ci'],'o filtro ligado já pega o novo');
 assert.equal(e.text('dg004.ci','composicao'),'Kit 7');assert.equal(e.text('dg004.ci','produto_modelo'),'M1 Listrada');
 e.all('composicao');e.base('Anúncio');e.change(e.medida('comprimento'),'25');
 assert.deepEqual(listed(d),['dg004.ci','b002.18'],'o Anúncio novo também');
 // A medida do Anúncio gravada no próprio cadastro (product-details.js saveProductAd) também faz a lista
 // reler ao voltar; abrir e fechar sem gravar, não. (O z2824 ainda não tem Anúncio: o filtro sai para abri-lo.)
 e.mOp('comprimento','Maior que');assert.ok(listed(d).includes('z2824'));
 d.querySelector('[data-edit-product="z2824"]').click();await tick(8);
 const ad=d.querySelector('[data-p2-medida-anuncio=comprimento_anuncio_cm]');
 assert.ok(ad&&!ad.disabled,'a caixa Anúncio do Comprimento, liberada');
 e.davinci.z2824.comprimento_anuncio_cm=40;
 e.change(ad,'40');await tick(10);
 assert.deepEqual(e.calls.filter(c=>c.method==='PUT').map(c=>[c.path,c.body]),[['/api/produto-regras/dg004.sp%2Ba020.sp',{cor_id:'C-VE'}],['/api/produto-regras/z2824',{comprimento_anuncio_cm:'40'}]]);
 d.getElementById('product-edit-cancel').click();await tick(10);
 assert.equal(e.called('/api/produto-regras/lista').length,3,'gravou a medida do Anúncio: a lista relê');
 e.mOp('comprimento','Maior que');
 assert.deepEqual(listed(d),['dg004.ci','b002.18','z2824'],'o filtro Anúncio já pega a medida nova');
 assert.equal(e.medida('comprimento').value,'25');
 d.querySelector('[data-edit-product="z2824"]').click();await tick(8);d.getElementById('product-edit-cancel').click();await tick(10);
 assert.equal(e.called('/api/produto-regras/lista').length,3,'sem gravar: não relê');
});

test('M-229: the Excel file stays the same with the new columns on and ignores the new filters',async()=>{
 const e=await excelPage(),d=e.document,before=(await e.download()).rows;
 d.querySelector('[data-bar-menu=layout]').click();d.querySelector('[data-bar-menu-box=layout] [data-layout-all]').click();
 for(const key of ['formato','garantia'])if(!d.querySelector(`[data-layout-filter-box=${key}]`))d.querySelector(`[data-bar-menu-box=layout] [data-layout-filter=${key}]`).click();
 e.change(d.querySelector('[data-layout-garantia-sem]'),true);
 d.querySelector('[data-layout-filter-none=formato]').click();assert.deepEqual(listed(d),[]);
 assert.deepEqual((await e.download()).rows,before,'o arquivo não muda');
});

// Título limpo (30/11/2026): a Descrição sem a cor e sem AVULSO/SALVADO quando a Cor e a Condição do
// produto já guardam isso (product-title.js). O nome no ERP e no Bling não muda: é só como a tela
// escreve. Os títulos são os reais de hoje; a Cor e as Condições vêm de um DaVinci de mentira (POST
// /api/produto-regras/lista), por código. [código, título no Bling, Cor do campo, Condições, Descrição].
const tlMala='Mala Lisa M2 tamanho 20 - Cinza Escuro (DT - DTLG014 - DT14) AVULSO SALVADO';
const tlLote='Lote ABS zABS-03 - 2 Mala 28 + 2 Mala 24 + 1 Frasqueira 12 AVULSO SALVADO';
const tlBobina='Bobina Stretch 50cmx0,25 micras - 3kg';
const tlCasos=[
 ['dg115.sp+a004.sp','Uranyx A17 Pro Max 12.128 - Vermelho + Relogio','Vermelho',['Novo'],'Uranyx A17 Pro Max 12.128 + Relogio'],
 ['z3001',tlMala,'Cinza Escuro',['Avulso','Salvado'],'Mala Lisa M2 tamanho 20 (DT - DTLG014 - DT14)'],
 ['z3002','Uranyx C2 4+256 Roxo AVULSO','Roxo',['Avulso'],'Uranyx C2 4+256'],
 ['z3003','Uranyx F105 12.64 - Preto + cartão 64GB AVULSO SALVADO AVULSO SALVADO','Preto',['Avulso','Salvado'],'Uranyx F105 12.64 + cartão 64GB'],
 ['z3004','Fone Uranyx UFB10 - Branco AVULSO','Branco',['Avulso'],'Fone Uranyx UFB10'],
 ['zabs-03',tlLote,'',['Avulso','Salvado'],'Lote ABS zABS-03 - 2 Mala 28 + 2 Mala 24 + 1 Frasqueira 12'],
 ['dg120.sp','Uranyx A18 Pro Max - S5 Edition 16.128 - Laranja','Laranja',[],'Uranyx A18 Pro Max - S5 Edition 16.128'],
 ['b019.12.24','Kit Malas Listrada M1 tamanho 12.24 Polegadas - Branca','Branco',[],'Kit Malas Listrada M1 tamanho 12.24 Polegadas'],
 ['b050.24','Mala Sinal P8 tamanho 24 - Preto (OM - PPB012 - Black - Premium - Extensiva / Roda Removivel)','Preto',[],'Mala Sinal P8 tamanho 24 (OM - PPB012 - Black - Premium - Extensiva / Roda Removivel)'],
 ['z3005','leite em po danone neoforte 400g AVULSO','',['Avulso'],'leite em po danone neoforte 400g'],
 ['i001',tlBobina,'',[],tlBobina],
];
// O que NÃO pode sair: campo Cor vazio, outra cor no campo, condição não marcada; e o que o campo guarda
// sem o título dizer (o selo e a busca valem do mesmo jeito). `null` na Cor = o DaVinci não respondeu
// por esse produto (ignorado).
const tlOutros=[
 ['dg116.sp','Uranyx A17 Pro Max 12.128 - Vermelho','',[],'Uranyx A17 Pro Max 12.128 - Vermelho'],
 ['dg117.sp','Uranyx A17 Pro Max 12.128 - Azul','Azul Escuro',[],'Uranyx A17 Pro Max 12.128 - Azul'],
 ['z3006','Uranyx C2 16.128 - Dourado AVULSO','Dourado',['Novo'],'Uranyx C2 16.128 AVULSO'],
 ['z3007','Capa lisa','Preto',['Avulso'],'Capa lisa'],
 ['z3008','Película de vidro','Azul Índigo',['Salvado'],'Película de vidro'],
 ['x.semresp','Sem resposta - Preto AVULSO',null,[],'Sem resposta - Preto AVULSO'],
];
const tlTodos=[...tlCasos,...tlOutros];
// casos: outros títulos no lugar dos de sempre; beforeOpen: o que o navegador já guardava (p2Page).
async function tituloPage({casos=tlTodos,beforeOpen}={}){
 const none={cor_id:null,condicao_ids:[],margem_min:null,margem_min_herdada:null,centro_custo:null,centro_custo_herdado:null,tem_linha:false,categoria_venda:null,categoria_venda_ativa:null,modelo:null,certificado_numero:null,condicao_resumo:'—',condicao_vigente:false,condicao_piso:null,fotos_count:null,videos_count:null,embalagens_count:null};
 const regras=Object.fromEntries(casos.filter(c=>c[2]!==null).map(([sku,,cor,condicoes])=>[sku,{...none,sku_base:sku,cor:cor||null,condicao_nomes:condicoes}]));
 const e=await listPage({products:casos.map(([sku,name],i)=>lp(sku,name,{position:100-i})),categories:[],beforeOpen,
  routes:{'/api/produto-regras/lista':body=>({body:{produtos:Object.fromEntries(body.produtos.filter(i=>regras[i.sku]).map(i=>[i.sku,regras[i.sku]])),ignorados:body.produtos.filter(i=>!regras[i.sku]).map(i=>i.sku),pode_editar:true}})}});
 e.desc=sku=>e.document.querySelector(`[data-product-select="${sku}"]`).closest('tr').children[1];
 e.selos=sku=>[...e.desc(sku).querySelectorAll('[data-p2-condicao]')];
 return e;
}

test('Título limpo: the rule — only what the Cor and the Condição already keep leaves the title, on the real titles of today',async()=>{
 const {dom}=await setup(),limpo=dom.window.eval('tituloLimpo');
 const lido=(nome,cor,condicoes)=>{const r=limpo(nome,cor,condicoes);return [r.texto,r.tirouCor,r.tirouCondicao];};
 for(const [,nome,cor,condicoes,esperado] of tlTodos.filter(c=>c[2]!==null))assert.equal(limpo(nome,cor,condicoes).texto,esperado,nome);
 const a17='Uranyx A17 Pro Max 12.128 - Vermelho + Relogio';
 assert.deepEqual(lido(a17,'Vermelho',[]),['Uranyx A17 Pro Max 12.128 + Relogio',true,false],'a cor sai; o acessório do kit (depois do " + ") fica');
 assert.deepEqual(lido(tlMala,'Cinza Escuro',['Avulso','Salvado']),['Mala Lisa M2 tamanho 20 (DT - DTLG014 - DT14)',true,true],'o parêntese do fornecedor fica no fim');
 assert.deepEqual(lido('leite em po danone neoforte 400g AVULSO','',['Avulso']),['leite em po danone neoforte 400g',false,true]);
 // Campo Cor vazio ou com OUTRA cor: a cor do título fica (a tela nunca esconde o que o campo não guarda).
 for(const cor of ['',null,undefined,'Azul','Vermelho Escuro'])assert.deepEqual(lido(a17,cor,[]),[a17,false,false],`Cor = ${cor}`);
 assert.equal(limpo('Mala X - Azul Escuro','Azul',[]).texto,'Mala X - Azul Escuro');
 assert.equal(limpo('Mala X - Azul','Azul Escuro',[]).texto,'Mala X - Azul');
 assert.equal(limpo('Mala X - Prata','Preto',[]).texto,'Mala X - Prata');
 // Apelidos da cor (01/12/2026, pedido do dono): "Tiffany" com a Cor "Azul Tiffany" e "Bordo"/"Bordô" com
 // a Cor "Burgundy" saem (títulos reais de b019, b054, b038 e z0378); só nesse sentido e só esses pares.
 assert.deepEqual(lido('Mala Listrada M1 tamanho 12 - Tiffany (DT - DTLG056 - DT32)','Azul Tiffany',[]),['Mala Listrada M1 tamanho 12 (DT - DTLG056 - DT32)',true,false],'"Tiffany" é apelido de "Azul Tiffany"');
 assert.equal(limpo('Kit Malas Listrada M1 tamanho 8.12.20.24 Polegadas - Tiffany + Acessórios','Azul Tiffany',[]).texto,'Kit Malas Listrada M1 tamanho 8.12.20.24 Polegadas + Acessórios');
 assert.equal(limpo('Mala Sorriso M6 tamanho 20 - Bordo (DT - DTLG115 - DT33)','Burgundy',[]).texto,'Mala Sorriso M6 tamanho 20 (DT - DTLG115 - DT33)');
 assert.equal(limpo('Mala Sorriso M6 tamanho 20 - Bordo (DT - DTLG115 - DT33) AVULSO SALVADO','Burgundy',['Salvado']).texto,'Mala Sorriso M6 tamanho 20 (DT - DTLG115 - DT33)','z0378');
 assert.equal(limpo('Kit 6 Malas Sorriso M6 - Bordô','Burgundy',[]).texto,'Kit 6 Malas Sorriso M6','com acento');
 assert.equal(limpo('Mala Chanfrada M3 tamanho 18 - BORDO','burgundy',[]).texto,'Mala Chanfrada M3 tamanho 18','maiúsculas');
 assert.equal(limpo('Mala Chanfrada M3 Bordo + Frasqueira','Burgundy',[]).texto,'Mala Chanfrada M3 + Frasqueira','apelido como última palavra');
 assert.equal(limpo('Mala Listrada M1 Tiffany','Azul Tiffany',[]).texto,'Mala Listrada M1','apelido como última palavra');
 assert.equal(limpo('Mala Sorriso M6 tamanho 20 - Burgundy','Burgundy',[]).texto,'Mala Sorriso M6 tamanho 20','o nome do campo continua valendo');
 // O que continua no título: outra cor, o apelido com outra Cor no campo, campo vazio, o sentido contrário.
 assert.equal(limpo('Kit Malas Mista M5 tamanho 8.18 Polegadas - Verde Tiffany','Azul Tiffany',[]).texto,'Kit Malas Mista M5 tamanho 8.18 Polegadas - Verde Tiffany','"Verde Tiffany" não é "Azul Tiffany"');
 assert.equal(limpo('Mala X - Tiffany','Verde Tiffany',[]).texto,'Mala X - Tiffany','o apelido é só da Azul Tiffany');
 assert.equal(limpo('Mala X - Bordo','Vinho',[]).texto,'Mala X - Bordo');
 assert.equal(limpo('Mala X - Bordo','',[]).texto,'Mala X - Bordo');
 assert.equal(limpo('Mala X - Azul Tiffany','Tiffany',[]).texto,'Mala X - Azul Tiffany','o sentido contrário não vale');
 assert.equal(limpo('Mala X - Burgundy','Bordo',[]).texto,'Mala X - Burgundy','o sentido contrário não vale');
 assert.equal(limpo('Mala X - Bordo Tiffany','Burgundy',[]).texto,'Mala X - Bordo Tiffany','depois do traço é o texto inteiro');
 // AVULSO / SALVADO só saem com a condição marcada; a de uma condição não marcada fica onde estava.
 assert.deepEqual(lido('Uranyx C2 4+256 Roxo AVULSO','Roxo',[]),['Uranyx C2 4+256 AVULSO',true,false]);
 assert.deepEqual(lido('Uranyx C2 4+256 Roxo AVULSO','Roxo',['Novo','Salvado']),['Uranyx C2 4+256 AVULSO',true,false],'Salvado não tira AVULSO');
 assert.deepEqual(lido('Fone Uranyx UFB10 - Branco AVULSO','',['Novo']),['Fone Uranyx UFB10 - Branco AVULSO',false,false]);
 assert.deepEqual(lido(tlMala,'',['Avulso']),['Mala Lisa M2 tamanho 20 - Cinza Escuro (DT - DTLG014 - DT14) SALVADO',false,true]);
 // M-201 (30/11/2026): "AVULSO SALVADO" é Salvado — com só Salvado marcado, o AVULSO junto do SALVADO
 // no fim sai também (antes voltava: "… (DT - DTLG014 - DT14) AVULSO"); sozinho, sem SALVADO, fica.
 assert.deepEqual(lido(tlMala,'',['Salvado']),['Mala Lisa M2 tamanho 20 - Cinza Escuro (DT - DTLG014 - DT14)',false,true]);
 assert.deepEqual(lido('Uranyx F110L 8.128 - Preto AVULSO SALVADO','Preto',['Salvado']),['Uranyx F110L 8.128',true,true],'z2819 com só Salvado: como na prévia');
 assert.deepEqual(lido('Uranyx F105 12.64 - Preto + cartão 64GB AVULSO SALVADO AVULSO SALVADO','Preto',['Salvado']),['Uranyx F105 12.64 + cartão 64GB',true,true],'z2814: as palavras repetidas também');
 assert.deepEqual(lido(tlLote,'',['Salvado']),['Lote ABS zABS-03 - 2 Mala 28 + 2 Mala 24 + 1 Frasqueira 12',false,true]);
 assert.deepEqual(lido('Mala X - Preto AVULSO (DT - 1) SALVADO','Preto',['Salvado']),['Mala X (DT - 1)',true,true],'o AVULSO antes do parêntese também');
 assert.deepEqual(lido('Mala Sinal P8 tamanho 24 - Preto AVARIADO','Preto',['Salvado']),['Mala Sinal P8 tamanho 24',true,true],'AVARIADO é do Salvado');
 assert.deepEqual(lido('Mala Sinal P8 tamanho 24 - Preto AVARIADO','Preto',['Avulso']),['Mala Sinal P8 tamanho 24 AVARIADO',true,false]);
 assert.deepEqual(lido('Mala X - Preto AVULSO (DT - 1)','Preto',['Avulso']),['Mala X (DT - 1)',true,true],'a palavra antes do parêntese também sai');
 // O traço que não é cor: o lote só perde AVULSO SALVADO, com qualquer Cor no campo; a bobina, nada.
 assert.deepEqual(lido(tlLote,'Preto',['Avulso','Salvado']),['Lote ABS zABS-03 - 2 Mala 28 + 2 Mala 24 + 1 Frasqueira 12',false,true]);
 assert.deepEqual(lido(tlLote,'Preto',[]),[tlLote,false,false]);
 assert.deepEqual(lido(tlBobina,'Preto',['Avulso','Salvado']),[tlBobina,false,false]);
 // A mesma cor escrita de outro jeito: feminino, sem acento, maiúsculas — depois do traço ou no fim.
 for(const [titulo,campo] of [['Branca','Branco'],['Preta','Preto'],['Amarela','Amarelo'],['Vermelha','Vermelho'],['Roxa','Roxo'],['Dourada','Dourado'],['Cinza Escura','Cinza Escuro']]){
  assert.equal(limpo(`Mala Lisa M2 tamanho 20 - ${titulo}`,campo,[]).texto,'Mala Lisa M2 tamanho 20',titulo);
  assert.equal(limpo(`Mala Lisa M2 ${titulo} + Frasqueira`,campo,[]).texto,'Mala Lisa M2 + Frasqueira',`${titulo} como última palavra`);
 }
 assert.equal(limpo('Kit 6 Malas Mista M5  - Azul Petroleo','Azul Petróleo',[]).texto,'Kit 6 Malas Mista M5');
 assert.equal(limpo('Mala X - PRETO','preto',[]).texto,'Mala X');
 // Nada tirado = o nome igualzinho (até os dois espaços); e a regra nunca deixa a Descrição vazia.
 for(const [nome,cor,condicoes] of [['Kit 6 Malas Lisa M2  - Preto','',[]],['Kit 6 Malas Lisa M2  - Preto','Azul',['Avulso']],['Caixa 390x280x565 ONDA C REF 20  (nova)','Preto',['Avulso','Salvado']],['Preto','Preto',[]],['AVULSO','',['Avulso']],['','Preto',['Avulso']]])
  assert.deepEqual(lido(nome,cor,condicoes),[nome,false,false],JSON.stringify(nome));
 assert.equal(limpo(null,'Preto',['Avulso']).texto,'');
});

test('Título limpo/M-200: the list shows the clean Descrição, the full name (the one from Bling) in the tip, and no Condição selo — the Condição is the column right after it',async()=>{
 const e=await tituloPage(),d=e.document;
 assert.deepEqual(e.heads(),['','Descrição','Condição','Produto modelo','Cor','Código','Modelo do certificado','Custo','Estoque'],'M-200: a Condição ligada no padrão, logo depois da Descrição (e o Modelo, desde 30/11/2026; M-212: e a Produto modelo)');
 for(const [sku,nome,cor,condicoes,esperado] of tlTodos){
  const cell=e.desc(sku),name=cell.querySelector('.p2-name');
  assert.equal(name.textContent,esperado,sku);
  assert.equal(name.title,nome,`${sku}: a dica do nome é o nome inteiro, como sempre`);assert.equal(name.dataset.editProduct,sku,'o nome continua abrindo o cadastro');
  // A dica da CÉLULA só existe quando a tela mostra outro texto.
  if(esperado===nome)assert.equal(cell.hasAttribute('title'),false,`${sku}: sem diferença, sem dica na célula`);else assert.equal(cell.title,nome,sku);
  assert.equal(e.text(sku,'cor'),cor||'—',`${sku}: a cor está na coluna Cor`);
  // M-200: nenhum selo ao lado do nome (nem Avulso nem Salvado); a Condição está na coluna dela.
  assert.equal(e.selos(sku).length,0,`${sku}: sem selo`);
  assert.deepEqual([...name.parentElement.children],[name],`${sku}: só o nome na célula`);
  assert.equal(e.text(sku,'condicao'),condicoes.join(', ')||'—',`${sku}: a coluna Condição, texto simples`);
  assert.equal(e.cell(sku,'condicao').querySelector('*'),null,`${sku}: a célula Condição continua só texto`);
 }
 // Os exemplos, um a um.
 assert.equal(e.desc('z3001').textContent,'Mala Lisa M2 tamanho 20 (DT - DTLG014 - DT14)','sem "Avulso" e "Salvado" grudados no nome');
 assert.equal(e.text('z3001','condicao'),'Avulso, Salvado');
 assert.equal(e.desc('zabs-03').querySelector('.p2-name').textContent,'Lote ABS zABS-03 - 2 Mala 28 + 2 Mala 24 + 1 Frasqueira 12');
 assert.equal(e.desc('z3006').querySelector('.p2-name').textContent,'Uranyx C2 16.128 AVULSO','Avulso não marcado: a palavra fica');
 assert.equal(e.desc('x.semresp').textContent,'Sem resposta - Preto AVULSO','sem resposta do DaVinci: o nome inteiro');
 assert.equal(d.querySelectorAll('.product-list tbody button:not(.p2-name):not(.p2-stock),.product-list tbody a').length,0,'só o nome e o Estoque abrem algo');
 assert.equal(d.querySelectorAll('.product-list tbody .p2-desc .p2-list-midia').length,0,'nenhum selo na Descrição');
 assert.equal(e.text('dg115.sp+a004.sp','condicao'),'Novo');
 // O nome guardado não muda: o cadastro abre com o nome inteiro.
 e.desc('z3004').querySelector('.p2-name').click();await tick(8);
 assert.equal(d.querySelector('#product-edit-form [name=name]').value,'Fone Uranyx UFB10 - Branco AVULSO');
});

test('Título limpo: without the DaVinci answer nothing leaves the title and there is no selo',async()=>{
 const e=await p2Page({products:tlTodos.map(([sku,name],i)=>lp(sku,name,{position:100-i})),categories:[]}),d=e.document;await tick(8);
 for(const [sku,nome] of tlTodos){
  const cell=d.querySelector(`[data-product-select="${sku}"]`).closest('tr').children[1];
  assert.equal(cell.textContent,nome,sku);assert.equal(cell.hasAttribute('title'),false);assert.equal(cell.querySelector('[data-p2-condicao]'),null);
 }
});

test('Título limpo: the bar search still finds by the full name and now by the Cor and the Condição too',async()=>{
 const e=await tituloPage(),d=e.document,dom=e.dom;
 const acha=(texto,esperado,nota)=>{searchFor(dom,d,texto);assert.deepEqual(listed(d),esperado,nota||texto);};
 // "Preto": o título limpo não diz mais, mas o nome inteiro e o campo Cor dizem; a "Capa lisa" só pelo campo.
 acha('preto',['z3003','b050.24','z3007','x.semresp']);
 assert.equal(e.desc('z3003').querySelector('.p2-name').textContent,'Uranyx F105 12.64 + cartão 64GB');
 acha('avulso',['z3001','z3002','z3003','z3004','zabs-03','z3005','z3006','z3007','x.semresp'],'pelo título ou pela condição marcada');
 acha('salvado',['z3001','z3003','zabs-03','z3008']);
 acha('novo',['dg115.sp+a004.sp','z3006'],'a condição Novo, que nunca esteve no título');
 acha('laranja',['dg120.sp']);
 acha('branco',['z3004','b019.12.24'],'"Branca" no título, Branco no campo');
 acha('branca',['b019.12.24'],'o nome inteiro continua valendo');
 acha('vermelho',['dg115.sp+a004.sp','dg116.sp'],'campo vazio: acha pelo título');
 acha('indigo',['z3008'],'a cor sem acento');acha('Índigo',['z3008']);
 acha('DTLG014',['z3001'],'o fornecedor do parêntese');acha('z3004',['z3004'],'o código');
 // Junto com os filtros da barra e do Layout, como antes.
 acha('avulso',['z3001','z3002','z3003','z3004','zabs-03','z3005','z3006','z3007','x.semresp']);
 e.only('condicao',['Salvado']);assert.deepEqual(listed(d),['z3001','z3003','zabs-03']);
 e.all('condicao');acha('',tlTodos.map(c=>c[0]));
});

test('Título limpo: the Excel has the clean Descrição plus Cor, Condição and "Nome no Bling", whatever the Layout shows',async()=>{
 const e=await excelPage(await tituloPage());
 let file=await e.download();
 assert.deepEqual(file.rows[0],['Código','Descrição','Cor','Condição','Categoria','Tag','Prioridade','Situação','Preço','Estoque','Nome no Bling','Produto modelo','Modelo do certificado','Modelo China','Cor China']);
 assert.deepEqual(file.rows.slice(1).map(r=>r[0]),tlTodos.map(c=>c[0]),'a lista inteira, na ordem da tela');
 const linha=sku=>file.rows.find(r=>r[0]===sku);
 for(const [sku,nome,cor,condicoes,esperado] of tlTodos){
  const r=linha(sku);
  assert.deepEqual([r[1],r[2],r[3],r[10]],[esperado,cor||null,condicoes.join(', ')||null,nome],sku);
 }
 // Tag de envio pela Condição (30/11/2026): sem tag no código, o Avulso + Salvado sai com "salvado" na coluna Tag.
 assert.deepEqual(linha('z3001'),['z3001','Mala Lisa M2 tamanho 20 (DT - DTLG014 - DT14)','Cinza Escuro','Avulso, Salvado',null,'salvado',null,'Ativo',1,5,tlMala]);
 assert.deepEqual(linha('dg120.sp'),['dg120.sp','Uranyx A18 Pro Max - S5 Edition 16.128','Laranja',null,null,'.sp',null,'Ativo',1,5,'Uranyx A18 Pro Max - S5 Edition 16.128 - Laranja']);
 assert.deepEqual(linha('x.semresp'),['x.semresp','Sem resposta - Preto AVULSO',null,null,null,null,null,'Ativo',1,5,'Sem resposta - Preto AVULSO'],'sem resposta do DaVinci: o nome inteiro e as duas colunas vazias');
 // As colunas do arquivo não dependem do Layout: sem a Cor e sem a Condição na tela, o arquivo é o mesmo.
 const antes=file.rows;
 e.column('cor',false);e.column('condicao',false);
 assert.deepEqual(e.heads(),['','Descrição','Produto modelo','Código','Modelo do certificado','Custo','Estoque']);
 file=await e.download();assert.deepEqual(file.rows,antes);
});

// Revisão de 30/11, achado 3: com " - " na parte principal, a cor só pode ser o texto depois do ÚLTIMO
// traço; a regra da última palavra vale só para o título sem traço. Antes, "Relógio Y - Preto Dourado"
// com Cor = Dourado virava "Relógio Y - Preto" (a tela e o Excel passavam a dizer outra cor).
// [código, título no Bling, Cor do campo, Condições, Descrição].
const tlDuasCores=[
 ['z3101','Relógio Y - Preto Dourado','Dourado',[],'Relógio Y - Preto Dourado'],
 ['z3102','Mala Xadrez - Preto e Branco','Branco',['Novo'],'Mala Xadrez - Preto e Branco'],
 ['z3103','Mala Xadrez - Preto e Branca + Frasqueira AVULSO','Branco',['Avulso'],'Mala Xadrez - Preto e Branca + Frasqueira'],
 ['z3104','Uranyx A18 Pro Max - S5 Edition 16.128 Laranja','Laranja',[],'Uranyx A18 Pro Max - S5 Edition 16.128 Laranja'],
];
test('Título limpo: with a dash in the main part only the text after the last dash can be the colour — a two-colour title loses nothing',async()=>{
 const {dom}=await setup(),limpo=dom.window.eval('tituloLimpo');
 const lido=(nome,cor,condicoes)=>{const r=limpo(nome,cor,condicoes);return [r.texto,r.tirouCor,r.tirouCondicao];};
 assert.deepEqual(lido('Relógio Y - Preto Dourado','Dourado',[]),['Relógio Y - Preto Dourado',false,false],'não vira "Relógio Y - Preto"');
 assert.deepEqual(lido('Mala Xadrez - Preto e Branco','Branco',[]),['Mala Xadrez - Preto e Branco',false,false],'não vira "Mala Xadrez - Preto e"');
 assert.deepEqual(lido('Mala Xadrez - Preto e Branca','Branco',[]),['Mala Xadrez - Preto e Branca',false,false],'o feminino também não');
 assert.deepEqual(lido('Mala X - Azul Cinza Escuro','Cinza Escuro',[]),['Mala X - Azul Cinza Escuro',false,false],'cor de duas palavras');
 for(const [,nome,cor,condicoes,esperado] of tlDuasCores)assert.equal(limpo(nome,cor,condicoes).texto,esperado,nome);
 // As condições marcadas continuam saindo, com a cor no lugar.
 assert.deepEqual(lido('Relógio Y - Preto Dourado (DT - 9) AVULSO SALVADO','Dourado',['Avulso','Salvado']),['Relógio Y - Preto Dourado (DT - 9)',false,true]);
 // O traço dizendo a cor do campo, inteira, continua saindo.
 assert.deepEqual(lido('Relógio Y - Preto Dourado','Preto Dourado',[]),['Relógio Y',true,false]);
 assert.deepEqual(lido('Uranyx A18 Pro Max - S5 Edition 16.128 - Laranja','Laranja',[]),['Uranyx A18 Pro Max - S5 Edition 16.128',true,false],'vale o último traço');
 // Sem " - " na parte principal a última palavra continua valendo: o traço sem espaços (o do código
 // "zABS-03") e o traço que só aparece depois do " + " não contam.
 assert.deepEqual(lido('Uranyx C2 4+256 Roxo AVULSO','Roxo',['Avulso']),['Uranyx C2 4+256',true,true]);
 assert.deepEqual(lido('Mala Lisa M2 Cinza Escuro + Frasqueira','Cinza Escuro',[]),['Mala Lisa M2 + Frasqueira',true,false]);
 assert.deepEqual(lido('Kit zABS-03 Preto','Preto',[]),['Kit zABS-03',true,false]);
 assert.deepEqual(lido('Uranyx C2 4+256 Roxo + Capa - Fumê','Roxo',[]),['Uranyx C2 4+256 + Capa - Fumê',true,false]);
});

test('Título limpo: a two-colour title after the dash shows whole in the list and in the Excel, with the Cor in its own column',async()=>{
 const e=await excelPage(await tituloPage({casos:tlDuasCores}));
 for(const [sku,nome,cor,,esperado] of tlDuasCores){
  const cell=e.desc(sku);
  assert.equal(cell.querySelector('.p2-name').textContent,esperado,sku);
  if(esperado===nome)assert.equal(cell.hasAttribute('title'),false,`${sku}: sem diferença, sem dica na célula`);else assert.equal(cell.title,nome,sku);
  assert.equal(e.text(sku,'cor'),cor,sku);
 }
 const file=await e.download();
 assert.deepEqual(file.rows.slice(1).map(r=>[r[0],r[1],r[2],r[3],r[10]]),tlDuasCores.map(([sku,nome,cor,condicoes,esperado])=>[sku,esperado,cor,condicoes.join(', ')||null,nome]));
});

// Revisão de 30/11, achado 1: a cor só sai da Descrição com a coluna Cor À VISTA. Com ela desligada no
// Layout (a escolha fica guardada no navegador; o "Limpar" desliga todas) a cor não apareceria em mais
// nenhum lugar da linha — então fica no título, como no Bling. AVULSO/SALVADO continuam saindo com a
// coluna Condição à vista (M-200; desligada, ficam: o teste seguinte). [código, Descrição com a coluna
// Cor desligada], na ordem do tlTodos.
const tlSemColunaCor=[
 ['dg115.sp+a004.sp','Uranyx A17 Pro Max 12.128 - Vermelho + Relogio'],
 ['z3001','Mala Lisa M2 tamanho 20 - Cinza Escuro (DT - DTLG014 - DT14)'],
 ['z3002','Uranyx C2 4+256 Roxo'],
 ['z3003','Uranyx F105 12.64 - Preto + cartão 64GB'],
 ['z3004','Fone Uranyx UFB10 - Branco'],
 ['zabs-03','Lote ABS zABS-03 - 2 Mala 28 + 2 Mala 24 + 1 Frasqueira 12'],
 ['dg120.sp','Uranyx A18 Pro Max - S5 Edition 16.128 - Laranja'],
 ['b019.12.24','Kit Malas Listrada M1 tamanho 12.24 Polegadas - Branca'],
 ['b050.24','Mala Sinal P8 tamanho 24 - Preto (OM - PPB012 - Black - Premium - Extensiva / Roda Removivel)'],
 ['z3005','leite em po danone neoforte 400g'],
 ['i001',tlBobina],
 ['dg116.sp','Uranyx A17 Pro Max 12.128 - Vermelho'],
 ['dg117.sp','Uranyx A17 Pro Max 12.128 - Azul'],
 ['z3006','Uranyx C2 16.128 - Dourado AVULSO'],
 ['z3007','Capa lisa'],
 ['z3008','Película de vidro'],
 ['x.semresp','Sem resposta - Preto AVULSO'],
];
test('Título limpo: with the Cor column off in the Layout the colour stays in the Descrição; AVULSO / SALVADO still leave while the Condição column shows (M-200: no selo)',async()=>{
 const e=await tituloPage(),d=e.document,casos=new Map(tlTodos.map(c=>[c[0],c]));
 const confere=(lista,nota)=>{
  assert.deepEqual(lista.map(c=>c[0]),tlTodos.map(c=>c[0]),'a lista inteira');
  for(const [sku,esperado] of lista){
   const [,nome,,condicoes]=casos.get(sku),cell=e.desc(sku),name=cell.querySelector('.p2-name');
   assert.equal(name.textContent,esperado,`${nota}: ${sku}`);assert.equal(name.title,nome,`${nota}: ${sku}, a dica do nome`);
   if(esperado===nome)assert.equal(cell.hasAttribute('title'),false,`${nota}: ${sku} sem diferença, sem dica na célula`);else assert.equal(cell.title,nome,`${nota}: ${sku}`);
   assert.equal(e.selos(sku).length,0,`${nota}: ${sku}, sem selo (M-200)`);
  }
 };
 const limpa=tlTodos.map(c=>[c[0],c[4]]);
 confere(limpa,'coluna Cor à vista');
 e.column('cor',false);
 assert.deepEqual(e.heads(),['','Descrição','Condição','Produto modelo','Código','Modelo do certificado','Custo','Estoque']);
 confere(tlSemColunaCor,'coluna Cor desligada');
 // De volta à vista, o título limpo de novo; "Limpar" desliga todas as colunas e "Marcar todas" liga.
 e.column('cor',true);confere(limpa,'coluna Cor de volta');
 // "Limpar" desliga também a Condição: o nome inteiro, como no Bling (revisão da M-200).
 e.layout().querySelector('[data-layout-none]').click();
 assert.deepEqual(e.heads(),['','Descrição']);confere(tlTodos.map(c=>[c[0],c[1]]),'Limpar');
 e.layout().querySelector('[data-layout-all]').click();
 assert.deepEqual(e.heads().slice(2,5),['Condição','Produto modelo','Cor']);confere(limpa,'Marcar todas');
 // A busca não depende da coluna: "preto" acha os mesmos com ela desligada.
 e.column('cor',false);searchFor(e.dom,d,'preto');
 assert.deepEqual(listed(d),['z3003','b050.24','z3007','x.semresp']);
 assert.equal(e.desc('z3003').querySelector('.p2-name').textContent,'Uranyx F105 12.64 - Preto + cartão 64GB');
});

// Revisão da M-200 (30/11/2026): sem o selo, a Condição só aparece na coluna Condição. Com ela DESLIGADA
// no Layout (o "Limpar", ou a escolha guardada de quem gravou o Layout depois da M-127 sem ligar a
// Condição), AVULSO/SALVADO ficam no nome, como a cor sem a coluna Cor e como no Produto x Anúncio
// (pxaNameCell) — antes sumiam da linha inteira. Com a coluna à vista (o padrão), nada muda.
// [código, Descrição com a coluna Cor à vista e a Condição desligada], na ordem do tlTodos.
const tlSemColunaCondicao=[
 ['dg115.sp+a004.sp','Uranyx A17 Pro Max 12.128 + Relogio'],
 ['z3001','Mala Lisa M2 tamanho 20 (DT - DTLG014 - DT14) AVULSO SALVADO'],
 ['z3002','Uranyx C2 4+256 AVULSO'],
 ['z3003','Uranyx F105 12.64 + cartão 64GB AVULSO SALVADO AVULSO SALVADO'],
 ['z3004','Fone Uranyx UFB10 AVULSO'],
 ['zabs-03',tlLote],
 ['dg120.sp','Uranyx A18 Pro Max - S5 Edition 16.128'],
 ['b019.12.24','Kit Malas Listrada M1 tamanho 12.24 Polegadas'],
 ['b050.24','Mala Sinal P8 tamanho 24 (OM - PPB012 - Black - Premium - Extensiva / Roda Removivel)'],
 ['z3005','leite em po danone neoforte 400g AVULSO'],
 ['i001',tlBobina],
 ['dg116.sp','Uranyx A17 Pro Max 12.128 - Vermelho'],
 ['dg117.sp','Uranyx A17 Pro Max 12.128 - Azul'],
 ['z3006','Uranyx C2 16.128 AVULSO'],
 ['z3007','Capa lisa'],
 ['z3008','Película de vidro'],
 ['x.semresp','Sem resposta - Preto AVULSO'],
];
test('Título limpo/M-200: with the Condição column off in the Layout AVULSO / SALVADO stay in the Descrição (no selo and no column would show them); the Excel does not change',async()=>{
 const e=await excelPage(await tituloPage()),nome=sku=>e.desc(sku).querySelector('.p2-name').textContent;
 const antes=(await e.download()).rows;
 e.column('condicao',false);
 assert.deepEqual(e.heads(),['','Descrição','Produto modelo','Cor','Código','Modelo do certificado','Custo','Estoque']);
 assert.deepEqual(tlSemColunaCondicao.map(c=>c[0]),tlTodos.map(c=>c[0]),'a lista inteira');
 for(const [sku,esperado] of tlSemColunaCondicao){
  const [,cheio]=tlTodos.find(c=>c[0]===sku);
  assert.equal(nome(sku),esperado,sku);assert.equal(e.selos(sku).length,0,`${sku}: sem selo`);
  if(esperado===cheio)assert.equal(e.desc(sku).hasAttribute('title'),false,sku);else assert.equal(e.desc(sku).title,cheio,sku);
 }
 // Os exemplos do relato: o z3001 (Avulso e Salvado) e o z3004 (Avulso) não perdem a condição da linha.
 assert.match(nome('z3001'),/AVULSO SALVADO$/);assert.match(nome('z3004'),/AVULSO$/);assert.match(nome('zabs-03'),/AVULSO SALVADO$/);
 // De volta à vista, o nome limpo de novo; o Excel é o mesmo com a coluna ligada ou desligada.
 e.column('condicao',true);
 for(const [sku,,,,limpo] of tlTodos)assert.equal(nome(sku),limpo,`${sku}: coluna Condição de volta`);
 e.column('condicao',false);
 assert.deepEqual((await e.download()).rows,antes,'o arquivo leva sempre a Condição e a Descrição limpa');
});

test('Título limpo/M-200: the Condição saved off in this browser (the Layout saved after M-127) keeps AVULSO / SALVADO in the name; z2819 with only Salvado',async()=>{
 const casos=[['z2819','Uranyx F110L 8.128 - Preto AVULSO SALVADO','Preto',['Salvado'],'Uranyx F110L 8.128'],['z3004','Fone Uranyx UFB10 - Branco AVULSO','Branco',['Avulso'],'Fone Uranyx UFB10']];
 const e=await tituloPage({casos,beforeOpen:win=>win.localStorage.setItem('erp.produtos2.colunas',mmGuardado(['cor','code','cost','stock']))});
 const nome=sku=>e.desc(sku).querySelector('.p2-name').textContent;
 // M-212: a Produto modelo não estava na escolha guardada: segue o padrão (ligada).
 assert.deepEqual(e.heads(),['','Descrição','Produto modelo','Cor','Código','Custo','Estoque'],'a Condição gravada desligada continua desligada');
 // Desligada: o nome sem a cor (a coluna Cor está à vista) e com a condição, como no Bling.
 assert.deepEqual(casos.map(c=>nome(c[0])),['Uranyx F110L 8.128 AVULSO SALVADO','Fone Uranyx UFB10 AVULSO']);
 e.column('condicao',true);
 assert.deepEqual(casos.map(c=>[nome(c[0]),e.text(c[0],'condicao')]),[['Uranyx F110L 8.128','Salvado'],['Fone Uranyx UFB10','Avulso']]);
});

test('Título limpo: the Cor column saved off in this browser — three colours of one model stay three different lines; the Excel keeps its Cor column',async()=>{
 const casos=[['dg121.sp','Uranyx A18 Pro Max 16.128 - Laranja','Laranja',[]],['dg122.sp','Uranyx A18 Pro Max 16.128 - Preto','Preto',['Avulso']],['dg123.sp','Uranyx A18 Pro Max 16.128 - Azul','Azul',[]]].map(c=>[...c,'Uranyx A18 Pro Max 16.128']);
 const e=await tituloPage({casos,beforeOpen:win=>win.localStorage.setItem('erp.produtos2.colunas','{"cor":false,"code":false,"cost":true,"stock":true}')});
 const nome=sku=>e.desc(sku).querySelector('.p2-name').textContent;
 assert.deepEqual(e.heads(),['','Descrição','Condição','Produto modelo','Modelo do certificado','Custo','Estoque'],'Condição, Modelo e Produto modelo não estão na escolha guardada: seguem o padrão (ligados)');
 assert.deepEqual(casos.map(c=>nome(c[0])),casos.map(c=>c[1]),'antes as três linhas saíam iguais: "Uranyx A18 Pro Max 16.128"');
 // M-200: sem selo; a escolha guardada (sem a chave condicao) segue o padrão novo, com a Condição ligada.
 assert.equal(e.selos('dg122.sp').length,0,'sem selo ao lado do nome');
 assert.equal(e.text('dg122.sp','condicao'),'Avulso','a condição na coluna Condição');
 for(const [sku] of casos)assert.equal(e.desc(sku).hasAttribute('title'),false,`${sku}: a tela mostra o nome inteiro, sem dica na célula`);
 // Ligando a coluna, a cor passa para ela e sai do título (a dica da célula volta a ter o nome inteiro).
 e.column('cor',true);
 assert.deepEqual(casos.map(c=>[nome(c[0]),e.text(c[0],'cor'),e.desc(c[0]).title]),casos.map(c=>[c[4],c[2],c[1]]));
 // O Excel leva sempre a coluna Cor: a Descrição dele continua limpa com a coluna desligada na tela.
 e.column('cor',false);
 assert.deepEqual(casos.map(c=>nome(c[0])),casos.map(c=>c[1]));
 const file=await (await excelPage(e)).download();
 assert.deepEqual(file.rows.slice(1).map(r=>[r[0],r[1],r[2],r[3],r[10]]),casos.map(c=>[c[0],c[4],c[2],c[3].join(', ')||null,c[1]]));
});

// Modelo da mala (30/11/2026): a mala traz tudo no nome — "Mala Lisa M2 tamanho 18 - Roxa (DT - DTLG014 -
// DT17)" = modelo NOSSO Lisa M2, fornecedor DT (DT Luggage), modelo da China DTLG014 e cor da China DT17.
// A lista fica com UMA coluna Modelo (o nosso: o Modelo do cadastro, que a carga preenche pelo nome) e,
// no produto que tem dados da China (o DaVinci os devolve em `china`, da Importação; o kit herda da mala
// dele), o modelo vira um link que abre a caixinha com Modelo China, Cor China, Fornecedor e a "Linha da
// tabela" (o modelo da linha da Tabela de Preços, `modelo_linha`: ABS, PP…). O parêntese do fornecedor
// perde o que esses campos guardam. Celular, eletro e acessório não mudam. Os títulos são os reais.
// M-212 (01/12/2026): o modelo NOSSO da mala passou para o Produto modelo (a carga da M-210: "Lisa M2"
// vira o cadastro "M2 Lisa"), numa coluna nova logo antes da Cor, e é ela que tem o link da China; a
// Modelo virou "Modelo do certificado" (o DaVinci manda vazio sem certificado; a célula mostra "—").
// [código, título no Bling, Cor, Produto modelo que o DaVinci devolve, modelo_linha, china, Descrição com
// as colunas Cor e Produto modelo à vista]. `null` na Cor = o DaVinci não respondeu por esse produto. O
// Modelo do certificado só o dg115.ci tem (mmCertificado).
const mmLisa={modelo:'DT-LG014',cor:'DT17',fornecedor:'DT Luggage'},mmOnda={modelo:'ppb810',cor:'grey blue',fornecedor:'Omaska'};
const mmLosangulo={modelo:'DT-XS5426',cor:'DT14',fornecedor:'DT Luggage'},mmMochila={modelo:'mochila',cor:'bege',fornecedor:'Omaska'};
const mmNomeOnda='Mala Onda P7 tamanho 24 - Azul Claro (OM - PPB810 - Grey Blue - Premium - Extensiva / Roda Removivel)';
const mmNomeMe2='Mala dt Executivo ME2 tamanho 20 - Preto (LAP-DT2588 - Black - Trava Tripla) tamanho 20';
const mmCasos=[
 ['b002.18','Mala Lisa M2 tamanho 18 - Roxa (DT - DTLG014 - DT17)','Roxo','M2 Lisa','ABS',mmLisa,'Mala Lisa M2 tamanho 18'],
 // O kit nunca teve o parêntese no nome: herda os dados da China da mala dele.
 ['b002.12.18','Kit Malas Lisa M2 tamanho 12.18 Polegadas - Roxa','Roxo','M2 Lisa','ABS',mmLisa,'Kit Malas Lisa M2 tamanho 12.18 Polegadas'],
 ['b111.24',mmNomeOnda,'Azul Claro','P7 Onda','PP (expansor e roda removível)',mmOnda,'Mala Onda P7 tamanho 24 (Premium - Extensiva / Roda Removivel)'],
 // Antes da carga: sem Produto modelo (o link é o "—"; a caixinha mostra a linha, ABS). O título escreve o
 // modelo sem a sigla (DT + XS5426).
 ['b039.20','Mala Losangulo M4 tamanho 20 - Cinza Escuro (DT - XS5426 - DT14)','Cinza Escuro',null,'ABS',mmLosangulo,'Mala Losangulo M4 tamanho 20'],
 // Dados da China sem modelo nenhum: o link é o "—".
 ['bp001','Mochila - Bege','Bege',null,null,mmMochila,'Mochila'],
 // Mala SEM dados da China na Importação: tudo como sempre (texto sem clique, o parêntese fica).
 ['b117.20',mmNomeMe2,'Preto','ME2 Executivo','Executiva ME2',null,mmNomeMe2],
 // Só o fornecedor não é dado da China (o DaVinci nunca manda assim; a tela não depende disso): texto.
 ['b118.20','Mala Executivo ME1 tamanho 20 - Prata (OM - X1)','Prata','ME1 Executivo','Executiva ME1',{modelo:'',cor:null,fornecedor:'Omaska'},'Mala Executivo ME1 tamanho 20 (OM - X1)'],
 // Celular: sem Produto modelo; o Modelo do certificado é o USM003.
 ['dg115.ci','Uranyx A17 Pro Max 12.128 - Vermelho','Vermelho',null,'USM003',null,'Uranyx A17 Pro Max 12.128'],
 ['a075','Chaveiro Poofy','',null,null,null,'Chaveiro Poofy'],
 ['x.semresp','Mala Lisa M2 tamanho 24 - Prata (DT - DTLG014 - DT13)',null,null,null,null,'Mala Lisa M2 tamanho 24 - Prata (DT - DTLG014 - DT13)'],
];
const mmTemChina=china=>!!(china&&(china.modelo||china.cor)),mmComChina=mmCasos.filter(c=>mmTemChina(c[5])).map(c=>c[0]);
const mmCertificado={'dg115.ci':'USM003'};
// A escolha de colunas como o Layout a grava neste navegador: TODAS as chaves, ligadas ou desligadas.
// São as 14 de antes da M-212 (sem produto_modelo): a escolha que quem já usava a lista tem guardada.
const mmGuardado=ligadas=>JSON.stringify(Object.fromEntries(['cor','code','model','number','category','sale_category','tag','cost_center','condicao','special','cost','photo','packaging','stock'].map(k=>[k,ligadas.includes(k)])));
async function modeloPage({beforeOpen}={}){
 const none={cor_id:null,condicao_ids:[],condicao_nomes:[],margem_min:null,margem_min_herdada:null,centro_custo:null,centro_custo_herdado:null,tem_linha:false,categoria_venda:null,categoria_venda_ativa:null,modelo:null,modelo_origem:null,modelo_linha:null,china:null,certificado_numero:null,condicao_resumo:'—',condicao_vigente:false,condicao_piso:null,fotos_count:null,videos_count:null,embalagens_count:null};
 const regras=Object.fromEntries(mmCasos.filter(c=>c[2]!==null).map(([sku,,cor,produtoModelo,linha,china])=>[sku,{...none,sku_base:sku,cor:cor||null,produto_modelo:produtoModelo,modelo:mmCertificado[sku]||null,modelo_linha:linha,china}]));
 // Sem resposta do DaVinci a coluna Modelo do certificado só cai na cópia do ERP (price_table) quando ela tem
 // certificado (M-212): o x.semresp tem só o modelo da linha (ABS) e fica "—".
 const e=await listPage({products:mmCasos.map(([sku,name],i)=>lp(sku,name,{position:100-i,...(sku==='x.semresp'?{price_table:{department:'Mala',pricing_id:'L9',model:'ABS'}}:{})})),categories:[],beforeOpen,
  routes:{'/api/produto-regras/lista':body=>({body:{produtos:Object.fromEntries(body.produtos.filter(i=>regras[i.sku]).map(i=>[i.sku,regras[i.sku]])),ignorados:body.produtos.filter(i=>!regras[i.sku]).map(i=>i.sku),pode_editar:true}})}});
 const d=e.document;
 e.desc=sku=>d.querySelector(`[data-product-select="${sku}"]`).closest('tr').children[1];
 e.nome=sku=>e.desc(sku).querySelector('.p2-name').textContent;
 e.modelo=sku=>e.cell(sku,'produto_modelo').querySelector('[data-p2-china]');
 e.pop=()=>d.querySelector('[data-p2-china-pop]');
 e.campos=()=>{const dl=e.pop().querySelector('dl');return [...dl.querySelectorAll('dt')].map(dt=>[dt.textContent,dt.nextElementSibling.textContent]);};
 return e;
}

test('Modelo da mala: the title rule — only what the China fields already keep leaves the supplier parenthesis; without them nothing changes',async()=>{
 const {dom}=await setup(),limpo=dom.window.eval('tituloLimpo');
 const lido=(nome,cor,condicoes,china)=>{const r=limpo(nome,cor,condicoes,china);return [r.texto,r.tirouCor,r.tirouCondicao,r.tirouChina];};
 const lisa='Mala Lisa M2 tamanho 18 - Roxa (DT - DTLG014 - DT17)';
 for(const [,nome,cor,,,china,esperado] of mmCasos.filter(c=>c[2]!==null))assert.equal(limpo(nome,cor,[],china).texto,esperado,nome);
 assert.deepEqual(lido(lisa,'Roxo',[],mmLisa),['Mala Lisa M2 tamanho 18',true,false,true]);
 assert.deepEqual(lido(lisa,'',[],mmLisa),['Mala Lisa M2 tamanho 18 - Roxa',false,false,true],'só o parêntese: a cor do título fica sem o campo Cor');
 // Sem o 4º argumento (quem já chamava) e sem modelo nem cor nele: igualzinho a antes.
 assert.deepEqual(lido(lisa,'Roxo',[]),['Mala Lisa M2 tamanho 18 (DT - DTLG014 - DT17)',true,false,false]);
 for(const china of [undefined,null,'',{},'DT-LG014',{fornecedor:'DT Luggage'},{modelo:' ',cor:null,fornecedor:'DT Luggage'}]){
  assert.deepEqual(lido(lisa,'Roxo',[],china),lido(lisa,'Roxo',[]),JSON.stringify(china));
  assert.deepEqual(lido(lisa,'',[],china),[lisa,false,false,false],JSON.stringify(china));
 }
 // A comparação: sem maiúsculas, espaços e hífens — nunca um pedaço.
 for(const [paren,china] of [['(DT - DTLG014 - DT17)',{modelo:'dt-lg014',cor:'dt 17',fornecedor:'dtluggage'}],['(DT - PPDT804 - DT02)',{modelo:'PP-DT804',cor:'DT02',fornecedor:'DT Luggage'}],['(OM - PPB088 - Grey Blue)',{modelo:'PPB088',cor:'grey blue',fornecedor:'omaska'}],['(OM - ALOB2058 - Black)',{modelo:'AL OB2058',cor:'black',fornecedor:'Omaska'}],['(DT - XS5426 - DT14)',mmLosangulo]])
  assert.equal(limpo(`Mala X tamanho 20 - Preto ${paren}`,'',[],china).texto,'Mala X tamanho 20 - Preto',paren);
 assert.equal(limpo('Mala Seta P5 tamanho 16 - Champanhe (OM - PPB088 - Champagn)','Champanhe',[],{modelo:'PPB088',cor:'champagne',fornecedor:'Omaska'}).texto,'Mala Seta P5 tamanho 16 (Champagn)','"Champagn" não é o campo inteiro: fica');
 assert.equal(limpo('Mala X (DT - DTLG01 - DT1)','',[],mmLisa).texto,'Mala X (DT - DTLG01 - DT1)','um pedaço do modelo ou da cor não é o campo');
 // Só sai a parte que o campo guarda; a sigla do fornecedor só no começo, com o nome dele começando por
 // ela, e só se o modelo ou a cor saiu.
 assert.equal(limpo(lisa,'',[],{modelo:'DT-LG056',cor:'DT17',fornecedor:'DT Luggage'}).texto,'Mala Lisa M2 tamanho 18 - Roxa (DTLG014)','outro modelo no campo: o do título fica');
 assert.equal(limpo(lisa,'',[],{modelo:'DT-LG014',cor:'DT02',fornecedor:'DT Luggage'}).texto,'Mala Lisa M2 tamanho 18 - Roxa (DT17)','outra cor no campo: a do título fica');
 assert.deepEqual(lido(lisa,'',[],{modelo:'DT-LG056',cor:'DT02',fornecedor:'DT Luggage'}),[lisa,false,false,false],'nem o modelo nem a cor: a sigla também fica');
 assert.equal(limpo(lisa,'',[],{...mmLisa,fornecedor:'Omaska'}).texto,'Mala Lisa M2 tamanho 18 - Roxa (DT)','DT não é o começo de Omaska');
 assert.equal(limpo(lisa,'',[],{modelo:'DT-LG014',cor:'DT17'}).texto,'Mala Lisa M2 tamanho 18 - Roxa (DT)','sem fornecedor no campo, a sigla fica');
 assert.equal(limpo('Mala X (DTLG014 - DT - DT17)','',[],mmLisa).texto,'Mala X (DT)','a sigla só sai quando é a primeira parte');
 assert.equal(limpo('Mala X (OM - XS5426 - DT14)','',[],{...mmLosangulo,fornecedor:'Omaska'}).texto,'Mala X (XS5426)','OM + XS5426 não é o modelo DT-XS5426');
 // O que sobra do parêntese fica nele; o que vem depois (AVULSO / SALVADO) segue a regra de sempre.
 assert.deepEqual(lido(mmNomeOnda,'Azul Claro',[],mmOnda),['Mala Onda P7 tamanho 24 (Premium - Extensiva / Roda Removivel)',true,false,true]);
 assert.equal(limpo('Mala Executivo ME1 tamanho 20 - Preto (DT - DTLG197E - DT02 - Duplo)','Preto',[],{modelo:'DT-LG197E',cor:'DT02',fornecedor:'DT Luggage'}).texto,'Mala Executivo ME1 tamanho 20 (Duplo)');
 const avulsa='Mala Lisa M2 tamanho 20 - Cinza Escuro (DT - DTLG014 - DT14) AVULSO SALVADO',china14={...mmLisa,cor:'DT14'};
 assert.deepEqual(lido(avulsa,'Cinza Escuro',['Avulso','Salvado'],china14),['Mala Lisa M2 tamanho 20',true,true,true]);
 assert.deepEqual(lido(avulsa,'',[],china14),['Mala Lisa M2 tamanho 20 - Cinza Escuro AVULSO SALVADO',false,false,true]);
 assert.deepEqual(lido(avulsa,'',['Avulso'],china14),['Mala Lisa M2 tamanho 20 - Cinza Escuro SALVADO',false,true,true]);
 // Não é o parêntese do fornecedor, não está no fim ou não há parêntese: nada sai (nem os dois espaços).
 for(const nome of ['Caixa 360x230x470 ONDA C REF 18 (nova)',mmNomeMe2,'Kit 6 Malas Lisa M2  - Preto','Kit Malas Lisa M2 tamanho 12.18 Polegadas - Roxa','(DT - DTLG014 - DT17)',''])
  assert.deepEqual(lido(nome,'',[],mmLisa),[nome,false,false,false],JSON.stringify(nome));
});

test('Modelo da mala/M-212: the Produto modelo cell is a link only for the product with China data, and it opens one small box anchored to the cell; the Modelo do certificado is only text',async()=>{
 const e=await modeloPage(),d=e.document,dom=e.dom;
 assert.deepEqual(e.heads(),['','Descrição','Condição','Produto modelo','Cor','Código','Modelo do certificado','Custo','Estoque'],'M-212: as duas no padrão (com a Condição da M-200)');
 // Com dados da China: o Produto modelo (ou "—") é um botão; sem eles, o texto de sempre ("—" sem nenhum).
 for(const [sku,,,modelo,,china] of mmCasos){
  const cell=e.cell(sku,'produto_modelo'),button=e.modelo(sku);
  assert.equal(e.cell(sku,'model').querySelector('button,a'),null,`${sku}: a coluna do certificado não tem mais o link da China`);
  if(!mmTemChina(china)){assert.equal(button,null,`${sku}: sem clique`);assert.equal(cell.querySelector('button'),null);continue;}
  assert.equal(button.tagName,'BUTTON');assert.equal(button.type,'button');assert.equal(button.className,'p2-link p2-modelo');
  assert.equal(button.textContent,modelo||'—',sku);assert.equal(button.dataset.p2China,sku);
  assert.equal(button.getAttribute('aria-haspopup'),'dialog');assert.equal(button.getAttribute('aria-expanded'),'false');
  assert.equal(button.tabIndex,0,'alcançável pelo teclado');assert.match(button.title,/ver o modelo e a cor da China$/);
 }
 assert.deepEqual([...d.querySelectorAll('[data-p2-china]')].map(b=>b.dataset.p2China),mmComChina);
 assert.deepEqual(['b117.20','b118.20','dg115.ci','a075','x.semresp'].map(sku=>[e.text(sku,'produto_modelo'),e.cell(sku,'produto_modelo').className,e.cell(sku,'produto_modelo').title]),[['ME2 Executivo','p2-num','ME2 Executivo'],['ME1 Executivo','p2-num','ME1 Executivo'],['—','p2-num',''],['—','p2-num',''],['—','p2-num','']],'mala sem dados da China (ou só com o fornecedor): o texto; sem Produto modelo (celular, acessório, sem resposta): "—"');
 // O Modelo do certificado: só o do certificado (o celular); "—" sem ele — também na mala e no produto sem
 // resposta do DaVinci (a cópia do ERP sem certificado não mostra o ABS da linha).
 assert.deepEqual(mmCasos.map(([sku])=>[sku,e.text(sku,'model')]),mmCasos.map(([sku])=>[sku,mmCertificado[sku]||'—']));
 assert.equal(e.cell('dg115.ci','model').title,'USM003');assert.equal(e.cell('b002.18','model').hasAttribute('title'),false);
 assert.equal(e.modelo('bp001').getAttribute('aria-label'),'Produto modelo —: ver o modelo e a cor da China');
 // O clique abre a caixinha (o menu da linha dos Anúncios, role=dialog) sem redesenhar nem abrir mais nada.
 const lisa=e.modelo('b002.18');
 lisa.click();
 const pop=e.pop();
 assert.ok(pop&&pop.classList.contains('lst-pop')&&pop.classList.contains('p2-china-pop'));
 assert.equal(pop.getAttribute('role'),'dialog');assert.equal(pop.dataset.p2ChinaPop,'b002.18');assert.equal(pop.getAttribute('aria-label'),'Modelo e cor da China de b002.18');
 assert.equal(pop.closest('.product-list')!==null,true,'mora dentro da lista: um desenho novo a leva embora');
 assert.match(pop.style.left,/^\d+px$/);assert.match(pop.style.top,/^\d+px$/);
 assert.equal(pop.querySelector('.lst-pop-title').textContent,'M2 Lisa','o título é o Produto modelo');
 assert.deepEqual(e.campos(),[['Modelo China','DT-LG014'],['Cor China','DT17'],['Fornecedor','DT Luggage'],['Linha da tabela','ABS']]);
 assert.deepEqual([...pop.querySelectorAll('dd')].map(dd=>dd.className),['p2-china-code p2-china-modelo','p2-china-code p2-china-cor','','']);
 assert.equal(lisa.getAttribute('aria-expanded'),'true');assert.equal(lisa.getAttribute('aria-controls'),pop.id);
 assert.equal(e.modelo('b002.18'),lisa,'a lista não foi redesenhada');
 assert.notEqual(d.body.dataset.productEditor,'true','não abre o cadastro');assert.equal(d.querySelector('.p2-stock-cell.is-open'),null,'nem o estoque');
 assert.equal(pop.querySelectorAll('button,a,input').length,0,'só leitura');
 // Clicar dentro não fecha; outro modelo troca (uma caixinha por vez).
 pop.querySelector('dd').click();assert.equal(e.pop(),pop);
 e.modelo('b111.24').click();
 assert.equal(d.querySelectorAll('[data-p2-china-pop]').length,1);assert.equal(e.pop().dataset.p2ChinaPop,'b111.24');
 assert.equal(lisa.getAttribute('aria-expanded'),'false');assert.equal(lisa.hasAttribute('aria-controls'),false);
 assert.equal(e.pop().querySelector('.lst-pop-title').textContent,'P7 Onda');
 assert.deepEqual(e.campos(),[['Modelo China','ppb810'],['Cor China','grey blue'],['Fornecedor','Omaska'],['Linha da tabela','PP (expansor e roda removível)']],'como a Importação guarda');
 // O kit herda os dados da mala; sem Produto modelo, "Sem modelo" (com a linha, que é outro texto).
 e.modelo('b002.12.18').click();assert.deepEqual(e.campos(),[['Modelo China','DT-LG014'],['Cor China','DT17'],['Fornecedor','DT Luggage'],['Linha da tabela','ABS']]);
 e.modelo('b039.20').click();assert.equal(e.pop().querySelector('.lst-pop-title').textContent,'Sem modelo');
 assert.deepEqual(e.campos(),[['Modelo China','DT-XS5426'],['Cor China','DT14'],['Fornecedor','DT Luggage'],['Linha da tabela','ABS']]);
 e.modelo('bp001').click();assert.equal(e.pop().querySelector('.lst-pop-title').textContent,'Sem modelo');
 assert.deepEqual(e.campos(),[['Modelo China','mochila'],['Cor China','bege'],['Fornecedor','Omaska']]);
 // Fecha: de novo no mesmo modelo, clique fora, Esc (o foco volta ao modelo), rolar e mudar a janela.
 const mochila=e.modelo('bp001'),esc=()=>d.dispatchEvent(new dom.window.KeyboardEvent('keydown',{key:'Escape',bubbles:true}));
 mochila.click();assert.equal(e.pop(),null);assert.equal(mochila.getAttribute('aria-expanded'),'false');
 mochila.click();assert.ok(e.pop());d.querySelector('.product-list thead th').click();assert.equal(e.pop(),null,'clique fora');
 // Esc com o foco no modelo: fecha e o foco fica nele; com o foco em lugar nenhum (o clique dentro da
 // caixinha tira o foco do botão), o Esc o devolve ao modelo.
 lisa.focus();lisa.click();assert.ok(e.pop(),'o foco no próprio modelo não fecha');
 esc();assert.equal(e.pop(),null,'Esc');assert.equal(d.activeElement,lisa);assert.equal(lisa.getAttribute('aria-expanded'),'false');
 lisa.click();lisa.blur();assert.equal(d.activeElement,d.body,'o foco saiu do botão sem ir para outro controle');assert.ok(e.pop(),'e a caixinha continua aberta');
 esc();assert.equal(e.pop(),null);assert.equal(d.activeElement,lisa,'o foco volta ao modelo');
 // Teclado: o Tab leva o foco a outro controle — a caixinha fecha e o Esc seguinte não puxa o foco de volta.
 const busca=d.querySelector('#catalog-search [name=query]'),estoque=d.querySelector('[data-product-select="b002.18"]').closest('tr').querySelector('button.p2-stock');
 lisa.focus();lisa.click();estoque.focus();
 assert.equal(e.pop(),null,'o foco foi para o Estoque: fecha');assert.equal(lisa.getAttribute('aria-expanded'),'false');assert.equal(lisa.hasAttribute('aria-controls'),false);
 esc();assert.equal(d.activeElement,estoque,'o Esc não tira o foco de onde a pessoa está');
 // Aberta com o foco já em outro controle (o clique não leva o foco ao botão em todo navegador): o Esc
 // fecha e deixa o foco onde está.
 busca.focus();lisa.click();assert.ok(e.pop());
 esc();assert.equal(e.pop(),null);assert.equal(d.activeElement,busca,'o foco fica na busca');
 lisa.focus();
 lisa.click();e.pop().dispatchEvent(new dom.window.Event('scroll'));assert.ok(e.pop(),'rolar dentro da caixinha não fecha');
 d.querySelector('.p2-list-frame').dispatchEvent(new dom.window.Event('scroll'));assert.equal(e.pop(),null,'rolar a lista');
 lisa.click();dom.window.dispatchEvent(new dom.window.Event('resize'));assert.equal(e.pop(),null,'mudar a janela');
 // Com um menu da barra aberto, o clique no modelo fecha o menu e abre a caixinha; qualquer desenho novo
 // da lista (aqui, abrir o Layout) leva a caixinha embora.
 e.layout();assert.equal(lisa.isConnected,false,'o Layout redesenha a lista');
 e.modelo('b002.18').click();assert.equal(d.querySelector('[data-bar-menu-box=layout]'),null);assert.equal(e.pop().dataset.p2ChinaPop,'b002.18');
 d.querySelector('[data-bar-menu=layout]').click();
 assert.equal(e.pop(),null,'desenho novo');assert.equal(d.querySelector('[data-p2-china][aria-expanded=true]'),null);
 d.querySelector('[data-bar-menu=layout]').click();
 // O nome continua abrindo o cadastro, com o nome inteiro (o do Bling).
 e.desc('b002.18').querySelector('.p2-name').click();await tick(8);
 assert.equal(d.querySelector('#product-edit-form [name=name]').value,'Mala Lisa M2 tamanho 18 - Roxa (DT - DTLG014 - DT17)');
});

test('Modelo da mala/M-212: the China parenthesis leaves the Descrição only with the Produto modelo column on, where the box opens',async()=>{
 const e=await modeloPage(),d=e.document;
 // Padrão (Cor e Produto modelo à vista): a cor sai e o parêntese perde o que a caixinha mostra.
 for(const [sku,nome,,,,,esperado] of mmCasos){
  const cell=e.desc(sku),name=cell.querySelector('.p2-name');
  assert.equal(name.textContent,esperado,sku);assert.equal(name.title,nome,`${sku}: a dica do nome é o nome inteiro (o do Bling)`);
  if(esperado===nome)assert.equal(cell.hasAttribute('title'),false);else assert.equal(cell.title,nome,sku);
 }
 // Sem a coluna Cor: a cor fica no nome e o parêntese continua saindo; sem as duas, o nome inteiro.
 e.column('cor',false);
 assert.deepEqual(['b002.18','b002.12.18','b111.24','dg115.ci'].map(e.nome),['Mala Lisa M2 tamanho 18 - Roxa','Kit Malas Lisa M2 tamanho 12.18 Polegadas - Roxa','Mala Onda P7 tamanho 24 - Azul Claro (Premium - Extensiva / Roda Removivel)','Uranyx A17 Pro Max 12.128 - Vermelho']);
 // M-212: desligar o Modelo do certificado não muda o nome (a caixinha não mora mais nele).
 e.column('model',false);
 assert.deepEqual(['b002.18','b111.24'].map(e.nome),['Mala Lisa M2 tamanho 18 - Roxa','Mala Onda P7 tamanho 24 - Azul Claro (Premium - Extensiva / Roda Removivel)']);
 e.column('produto_modelo',false);
 for(const [sku,nome] of mmCasos)assert.equal(e.nome(sku),nome,sku);
 assert.equal(d.querySelector('[data-p2-china]'),null);
 // Só a coluna Produto modelo desligada (a Cor à vista): a cor sai, o parêntese fica inteiro — como era antes.
 e.column('cor',true);
 assert.deepEqual(['b002.18','b111.24','b039.20','bp001'].map(e.nome),['Mala Lisa M2 tamanho 18 (DT - DTLG014 - DT17)','Mala Onda P7 tamanho 24 (OM - PPB810 - Grey Blue - Premium - Extensiva / Roda Removivel)','Mala Losangulo M4 tamanho 20 (DT - XS5426 - DT14)','Mochila']);
});

// Decisão do dono (30/11/2026): a coluna Modelo entra nas colunas do PADRÃO (a imagem aprovada mostra a
// lista com ela à vista). Quem já guardou uma escolha no Layout deste navegador continua com a dele.
// M-212 (01/12/2026): padrão novo — Condição, Produto modelo, Cor, Código, Modelo do certificado, Custo e
// Estoque. A Produto modelo (130px, a largura que a Modelo tinha) vem ligada para ninguém perder da tela o
// nome do modelo da mala; quem guardou a escolha antes dela recebe a Produto modelo como a Modelo estava
// guardada (ligada → ligada; desligada → desligada), só até mexer no Layout. O Modelo do certificado: 156px.
test('Modelo da mala/M-212: Produto modelo and Modelo do certificado are on by default — 130px and 156px — and a Layout saved in this browser keeps the choice; saved before the Produto modelo existed, it comes on by the new default the first time (Modelo on or off)',async()=>{
 const padrao=await modeloPage(),d=padrao.document;
 assert.deepEqual(padrao.heads(),['','Descrição','Condição','Produto modelo','Cor','Código','Modelo do certificado','Custo','Estoque']);
 assert.equal(padrao.dom.window.localStorage.getItem('erp.produtos2.colunas'),null,'nada guardado: é o padrão');
 assert.deepEqual([...padrao.layout().querySelectorAll('[data-layout-column]')].filter(i=>i.checked).map(i=>i.dataset.layoutColumn),['condicao','produto_modelo','cor','code','model','cost','stock']);
 // Layout: "Produto modelo" logo antes de "Cor". M-229: a Produto modelo ganhou "Filtrar"; a Modelo continua sem.
 const linhas=[...padrao.layout().querySelectorAll('[data-layout-row]')];
 assert.deepEqual(linhas.slice(0,5).map(r=>[r.dataset.layoutRow,r.querySelector('label').textContent]),[['condicao','Condição'],['produto_modelo','Produto modelo'],['cor','Cor'],['code','Código (SKU)'],['model','Modelo do certificado']]);
 assert.equal(padrao.layout().querySelector('[data-layout-filter="model"]'),null,'model: sem Filtrar');
 assert.equal(padrao.layout().querySelector('[data-layout-filter="produto_modelo"]').textContent,'Filtrar');
 assert.equal(padrao.nome('b002.18'),'Mala Lisa M2 tamanho 18');assert.equal(padrao.modelo('b002.18').textContent,'M2 Lisa');
 assert.equal(padrao.text('dg115.ci','model'),'USM003','o celular mostra o modelo do certificado, em texto');
 assert.equal(padrao.text('dg115.ci','produto_modelo'),'—');
 // A largura: na tabela (a soma das colunas à vista) e no CSS, que andam juntos; o enchimento do
 // link não tira espaço do texto (margem negativa) e o título da caixinha quebra como os valores.
 assert.equal(d.querySelector('.product-list table.p2-list').style.minWidth,`${32+280+110+130+90+130+156+110+110}px`);
 const css=fs.readFileSync(path.join(assets,'bling-layout.css'),'utf8'),regra=sel=>{const i=css.indexOf(sel+'{');assert.ok(i>=0,sel);return css.slice(i+sel.length+1,css.indexOf('}',i));};
 assert.equal(regra('.p2-grid .p2-col-produto_modelo,.p2-grid .p2-col-number'),'width:130px');
 assert.equal(regra('.p2-grid .p2-col-model'),'width:156px');
 assert.doesNotMatch(regra('.p2-grid .p2-col-cor,.p2-grid .p2-col-photo'),/130/);
 const link=regra('.p2-grid .p2-modelo');
 assert.match(link,/(^|;)padding:1px 6px(;|$)/);assert.match(link,/(^|;)margin:0 -6px(;|$)/);assert.match(link,/(^|;)max-width:calc\(100% \+ 12px\)(;|$)/);assert.match(link,/(^|;)text-overflow:ellipsis(;|$)/);
 assert.match(regra('.lst-pop .p2-china-title'),/(^|;)overflow-wrap:anywhere(;|$)/,'um modelo comprido sem espaço não vaza da caixinha');
 assert.match(regra('.p2-china-rows dd'),/(^|;)overflow-wrap:anywhere(;|$)/);
 // Escolha guardada com Modelo DESLIGADA (antes da M-212, sem a chave produto_modelo): a Modelo do certificado
 // continua desligada e a Produto modelo, opção nova, vem pelo padrão novo — ligada, com o link e o nome limpo
 // (revisão de 01/12/2026: o pedido só fala de quem tinha a Modelo ligada; o resto segue o padrão). Sem ela, o
 // nome do modelo da mala (que a carga tirou do digitado) não apareceria em coluna nenhuma.
 const desligada=await modeloPage({beforeOpen:win=>win.localStorage.setItem('erp.produtos2.colunas',mmGuardado(['cor','code','cost','stock']))});
 assert.deepEqual(desligada.heads(),['','Descrição','Produto modelo','Cor','Código','Custo','Estoque']);
 assert.equal(desligada.modelo('b002.18').textContent,'M2 Lisa');
 assert.equal(desligada.nome('b002.18'),'Mala Lisa M2 tamanho 18');
 assert.equal(desligada.layout().querySelector('[data-layout-column=model]').checked,false);
 assert.equal(desligada.layout().querySelector('[data-layout-column=produto_modelo]').checked,true);
 assert.equal(desligada.dom.window.localStorage.getItem('erp.produtos2.colunas'),mmGuardado(['cor','code','cost','stock']),'nada gravado sem mexer no Layout');
 // Guardada com outra coluna ligada e Modelo desligada (quem só ligou a Tag de envio, que saiu na M-363): idem, e a escolha dela fica guardada.
 const tag=await modeloPage({beforeOpen:win=>win.localStorage.setItem('erp.produtos2.colunas',mmGuardado(['cor','code','tag','cost','stock']))});
 assert.deepEqual(tag.heads(),['','Descrição','Produto modelo','Cor','Código','Custo','Estoque']);
 // Desligada pela pessoa depois disso, fica desligada.
 tag.column('produto_modelo',false);
 const semProdutoModelo=tag.dom.window.localStorage.getItem('erp.produtos2.colunas');
 assert.equal(JSON.parse(semProdutoModelo).produto_modelo,false);assert.equal(JSON.parse(semProdutoModelo).tag,true);
 const deNovo=await modeloPage({beforeOpen:win=>win.localStorage.setItem('erp.produtos2.colunas',semProdutoModelo)});
 assert.deepEqual(deNovo.heads(),['','Descrição','Cor','Código','Custo','Estoque']);
 // Guardada com Modelo LIGADA (quem já usava a coluna): continua ligada e, M-212, recebe a Produto modelo ligada
 // na primeira vez — com o link e o nome limpo, como quem via o modelo da mala na Modelo.
 const ligada=await modeloPage({beforeOpen:win=>win.localStorage.setItem('erp.produtos2.colunas',mmGuardado(['code','model','stock']))});
 assert.deepEqual(ligada.heads(),['','Descrição','Produto modelo','Código','Modelo do certificado','Estoque']);
 assert.equal(ligada.modelo('b002.18').textContent,'M2 Lisa');assert.equal(ligada.nome('b002.18'),'Mala Lisa M2 tamanho 18 - Roxa');
 assert.equal(ligada.dom.window.localStorage.getItem('erp.produtos2.colunas'),mmGuardado(['code','model','stock']),'nada gravado sem mexer no Layout');
 // Só nessa: desligada pela pessoa, fica desligada (a Modelo do certificado ligada não a religa).
 ligada.column('produto_modelo',false);
 const escolha=ligada.dom.window.localStorage.getItem('erp.produtos2.colunas');
 assert.deepEqual([JSON.parse(escolha).produto_modelo,JSON.parse(escolha).model],[false,true]);
 const outraVez=await modeloPage({beforeOpen:win=>win.localStorage.setItem('erp.produtos2.colunas',escolha)});
 assert.deepEqual(outraVez.heads(),['','Descrição','Código','Modelo do certificado','Estoque']);
 // Quem desliga a coluna no padrão fica com a escolha guardada, e ela vale ao recarregar.
 padrao.column('model',false);
 const guardado=padrao.dom.window.localStorage.getItem('erp.produtos2.colunas');
 assert.deepEqual([JSON.parse(guardado).model,JSON.parse(guardado).produto_modelo],[false,true]);
 const depois=await modeloPage({beforeOpen:win=>win.localStorage.setItem('erp.produtos2.colunas',guardado)});
 assert.deepEqual(depois.heads(),['','Descrição','Condição','Produto modelo','Cor','Código','Custo','Estoque']);
});

// M-212 (01/12/2026): o exemplo real do pedido — a busca "Listrada M1 tamanho 12.24" acha os 8 kits; antes
// a coluna Modelo dizia "Listrada M1" (o digitado); depois da carga da M-210, a Produto modelo diz
// "M1 Listrada" (com o link da China) e o Modelo do certificado "—" (mala sem certificado). Os códigos são
// os do pedido; os dados da China e as cores, de mentira (só aqui).
const M212_KITS=['b019.12.24','b017.12.24','b015.12.24','b014.12.24','b008.12.24','b007.12.24','b006.12.24','b005.12.24'];
// A cópia da Tabela de Preços que a LISTA tem de verdade: o produto leve do /state (api.py, light_product) só
// leva as chaves de LIGHT_PRICE_TABLE, sem as vazias — lidas do próprio api.py, para o teste não montar a
// lista com um dado que o servidor não manda (revisão de 01/12/2026: o nome do certificado faltava).
const LIGHT_PRICE_TABLE=(()=>{const src=fs.readFileSync(path.resolve(__dirname,'../app/erp_local/api.py'),'utf8'),m=src.match(/^LIGHT_PRICE_TABLE = \(([^)]*)\)/m);assert.ok(m,'LIGHT_PRICE_TABLE em api.py');return [...m[1].matchAll(/"([^"]+)"/g)].map(x=>x[1]);})();
const tabelaLeve=t=>Object.fromEntries(LIGHT_PRICE_TABLE.filter(k=>![undefined,null,''].includes(t[k])).map(k=>[k,t[k]]));
const m212China={modelo:'DT-LG001',cor:'DT02',fornecedor:'DT Luggage'};
test('M-212: "Listrada M1 tamanho 12.24" finds the 8 kits — Produto modelo "M1 Listrada" with the China link, Modelo do certificado "—"; without the DaVinci both are "—"',async()=>{
  const cores=['Azul','Preto','Rosa','Vinho','Verde','Cinza','Roxa','Branco'];
  const kits=M212_KITS.map((sku,i)=>lp(sku,`Kit Malas Listrada M1 tamanho 12.24 - ${cores[i]}`,{position:50-i,price_table:{department:'Mala',pricing_id:'LB-'+sku,model:'ABS'}}));
  // dg116.ci: certificado Anatel SEM número na cópia (o modelo é o da linha, USM004, como no DaVinci sem número).
  const dg116=tabelaLeve({line:'dg116',line_name:'Uranyx A18',department:'Celular',pricing_id:'L116',ean:'',certificate:'Anatel',certificate_number:'',certificate_valid_until:'',model:'USM004',warranty_months:12});
  const outros=[lp('b019.20','Mala Listrada M1 tamanho 20 - Azul',{position:10}),lp('dg115.ci','Uranyx A17 Pro Max 12.128 - Vermelho',{position:9,price_table:tabelaLeve(lineDg115)}),lp('dg116.ci','Uranyx A18 12.128 - Azul',{position:8,price_table:dg116})];
  const none={cor_id:null,condicao_ids:[],condicao_nomes:[],centro_custo:null,centro_custo_herdado:'Mala',tem_linha:true,categoria_venda:null,modelo:null,modelo_origem:null,modelo_linha:'ABS',china:null,certificado_numero:null,condicao_resumo:'—',condicao_vigente:false,condicao_piso:null,fotos_count:null,videos_count:null,embalagens_count:null,produto_modelo:null};
  const regras={...Object.fromEntries(M212_KITS.map((sku,i)=>[sku,{...none,sku_base:sku,cor:cores[i],produto_modelo:'M1 Listrada',produto_modelo_id:'MD-M1',china:m212China}])),
    'b019.20':{...none,sku_base:'b019.20',cor:'Azul',produto_modelo:'M1 Listrada',produto_modelo_id:'MD-M1',china:m212China},
    'dg115.ci':{...none,sku_base:'dg115',centro_custo_herdado:'Celular',modelo:'USM003',modelo_origem:'certificado',certificado_numero:'07197-26-18234',modelo_linha:'USM003'}};
  const lista=body=>({body:{produtos:Object.fromEntries(body.produtos.filter(i=>regras[i.sku]).map(i=>[i.sku,regras[i.sku]])),ignorados:[],pode_editar:true}});
  const e=await listPage({products:[...kits,...outros],categories:[],routes:{'/api/produto-regras/lista':lista}}),d=e.document;
  searchFor(e.dom,d,'Listrada M1 tamanho 12.24');
  assert.deepEqual(listed(d),M212_KITS,'os 8 kits do pedido');
  assert.deepEqual(e.heads(),['','Descrição','Condição','Produto modelo','Cor','Código','Modelo do certificado','Custo','Estoque']);
  for(const sku of M212_KITS){
    assert.equal(e.text(sku,'produto_modelo'),'M1 Listrada',sku);assert.equal(e.text(sku,'model'),'—',sku);
    const link=e.cell(sku,'produto_modelo').querySelector('[data-p2-china]');
    assert.ok(link,`${sku}: o link da China`);assert.equal(link.title,'M1 Listrada: ver o modelo e a cor da China');
    assert.equal(e.cell(sku,'model').querySelector('button,a'),null);
  }
  assert.doesNotMatch(d.querySelector('.product-list tbody').textContent,/Listrada M1(?! tamanho)/,'o "Listrada M1" digitado não aparece em coluna nenhuma (só no nome)');
  // A caixinha: o título é o Produto modelo; o resto como antes (a linha da Tabela de Preços, ABS, é outro texto).
  e.cell('b019.12.24','produto_modelo').querySelector('[data-p2-china]').click();
  const pop=d.querySelector('[data-p2-china-pop]');
  assert.equal(pop.querySelector('.lst-pop-title').textContent,'M1 Listrada');
  assert.deepEqual([...pop.querySelectorAll('dt')].map(dt=>[dt.textContent,dt.nextElementSibling.textContent]),[['Modelo China','DT-LG001'],['Cor China','DT02'],['Fornecedor','DT Luggage'],['Linha da tabela','ABS']]);
  // O celular continua com o modelo do certificado; sem Produto modelo, "—".
  searchFor(e.dom,d,'');
  assert.deepEqual([e.text('dg115.ci','produto_modelo'),e.text('dg115.ci','model')],['—','USM003']);
  // Sem resposta do DaVinci (a reserva): Produto modelo "—" e Modelo do certificado "—" (nunca o ABS da linha).
  const off=await listPage({products:[...kits,...outros],categories:[],routes:{'/api/produto-regras/lista':{status:503,body:{}}}});
  searchFor(off.dom,off.document,'Listrada M1 tamanho 12.24');
  for(const sku of M212_KITS){assert.deepEqual([off.text(sku,'produto_modelo'),off.text(sku,'model')],['—','—'],sku);assert.equal(off.cell(sku,'produto_modelo').querySelector('button'),null);}
  searchFor(off.dom,off.document,'');
  assert.equal(off.text('dg115.ci','model'),'USM003','com certificado na cópia do ERP, o modelo dele');
  // Certificado só pelo nome (sem número) na cópia leve: tem certificado, como o cadastro lê (nome ou número).
  assert.deepEqual(dg116,{department:'Celular',pricing_id:'L116',model:'USM004',certificate:'Anatel'},'o produto leve leva o nome do certificado');
  assert.equal(off.text('dg116.ci','model'),'USM004','com certificado sem número, o modelo da cópia (o da linha), como o cadastro');
});

// M-213 (01/12/2026): a lista do Produtos 2 sem a linha vertical entre as colunas, como a Tabela de Preços
// (só o border-left do .p2-num, só na lista); o painel de estoque da direita (Entrada e Saída) fica com o
// traço. O exemplo do pedido: a busca "Listrada M1 tamanho 12.24", o nome à esquerda e Cor, Código,
// Categoria e Custo ("181,00") no centro.
test('M-213: the list has no vertical line between the columns, header and body, still centred and the Descrição on the left; the stock panel keeps its line in Entrada and Saída',async()=>{
  const kits=M212_KITS.map((sku,i)=>lp(sku,`Kit Malas Listrada M1 tamanho 12.24 - Azul ${i+1}`,{position:50-i,cost_price:'181.0000',category:{id:'kM'}}));
  const e=await listPage({products:kits,categories:[{id:'kM',name:'Mala Kit',path:'Mala Kit',status:'active'}]}),d=e.document,w=e.dom.window;
  searchFor(e.dom,d,'Listrada M1 tamanho 12.24');
  assert.deepEqual(listed(d),M212_KITS);
  e.column('category',true);
  withRealCss(d);
  const css=el=>w.getComputedStyle(el),row=d.querySelector('[data-product-select="b019.12.24"]').closest('tr');
  const cabecalho=[...d.querySelectorAll('.product-list table.p2-list thead th')],corpo=[...row.children];
  assert.equal(cabecalho.length,corpo.length);
  for(const el of [...cabecalho,...corpo])assert.equal(css(el).borderLeftWidth,'0px',`${el.tagName} ${el.dataset.column||el.textContent}: sem a linha vertical`);
  // As colunas no centro; a Descrição (e a seleção) como antes.
  for(const key of ['cor','code','category','cost']){
    assert.equal(css(e.cell('b019.12.24',key)).textAlign,'center',key);
    assert.equal(css(d.querySelector(`.product-list thead th[data-column="${key}"]`)).textAlign,'center',key);
  }
  assert.equal(e.text('b019.12.24','cost'),'181,00');
  assert.equal(css(corpo[1]).textAlign,'left','a Descrição à esquerda');assert.match(corpo[1].textContent,/^Kit Malas Listrada M1 tamanho 12\.24/);
  // O traço de cima de cada linha continua (o da Tabela de Preços).
  assert.equal(css(corpo[2]).borderTopWidth,'1px');assert.equal(css(corpo[2]).borderTopColor,'rgb(229, 231, 235)');
  // O painel de estoque da direita não muda: Entrada e Saída com o traço de hoje.
  e.cell('b019.12.24','stock').querySelector('button.p2-stock').click();await tick(4);
  const lados=[...d.querySelectorAll('.p2-side table.p2-moves thead th.p2-num')];
  assert.deepEqual(lados.map(th=>th.textContent),['Entrada','Saída']);
  for(const el of [...lados,...d.querySelectorAll('.p2-side table.p2-moves tbody td.p2-num')]){
    assert.deepEqual([css(el).borderLeftWidth,css(el).borderLeftStyle,css(el).borderLeftColor],['1px','solid','rgb(229, 231, 235)']);
  }
});

// M-238 (02/12/2026, Prévia 68): dentro do DaVinci (o navigation.js repete o <html data-tema> da pessoa; aqui,
// à mão) a lista do Produtos 2 fica no padrão das listas: cabeçalho na cor do cabeçalho com letra preta
// 11px/700, a linha com o mouse inteira nessa cor, uma moldura de 0,75px e raio de 4px; o Layout aceso fica
// cheio na cor. O /erp sozinho fica como está (a M-213, acima, continua valendo). O estoque da direita segue a
// M-254 (item 8 troca de propósito o visual dele da M-238): sem o traço, cabeçalho na cor do cabeçalho, 700, e a
// linha com o mouse dele pela regra dele, fora do seletor da M-238. O mouse não existe no jsdom: a regra é
// conferida pelo seletor (sem o :hover).
test('M-238: inside DaVinci the Produtos list has the theme header and hovered row and one 0.75px frame, the lit Layout is filled; the stock panel follows M-254 and the /erp alone stays',async()=>{
  const kits=M212_KITS.map((sku,i)=>lp(sku,`Kit Malas Listrada M1 tamanho 12.24 - Azul ${i+1}`,{position:50-i,cost_price:'181.0000',category:{id:'kM'}}));
  const e=await listPage({products:kits,categories:[{id:'kM',name:'Mala Kit',path:'Mala Kit',status:'active'}]}),d=e.document,w=e.dom.window;
  e.column('category',true);d.body.click();
  withRealCss(d);
  const css=el=>w.getComputedStyle(el),root=d.documentElement;
  const regra=fs.readFileSync(path.join(assets,'bling-layout.css'),'utf8').match(/\n(:root\[data-tema\] :is\([^)]*\)>tbody>tr[^{]*:hover[^{]*)\{background-color:var\(--tema-cabecalho\)\}/)[1];
  const mouse=regra.replace(':hover','');
  const ths=()=>[...d.querySelectorAll('.product-list table.p2-list thead th')],linha=()=>d.querySelector('[data-product-select="b019.12.24"]').closest('tr');
  const moldura=()=>css(d.querySelector('.product-list .p2-list-frame'));
  // Fora do DaVinci: cabeçalho branco 600 e a moldura de 1px, como antes.
  assert.deepEqual([css(ths()[1]).backgroundColor,css(ths()[1]).fontWeight],['rgb(255, 255, 255)','600']);
  assert.equal(moldura().borderTopWidth,'1px');assert.equal(linha().children[1].matches(mouse),false);
  root.setAttribute('data-tema','verde');
  assert.equal(css(root).getPropertyValue('--tema-cabecalho').trim(),'rgb(214,236,222)');
  for(const th of ths()){const c=css(th);assert.deepEqual([c.backgroundColor,c.color,c.fontSize,c.fontWeight,c.whiteSpace,c.borderLeftWidth],['var(--tema-cabecalho)','var(--tema-cabecalho-texto)','11px','700','normal','0px'],th.textContent);}
  // Alinhamento de antes: a Descrição à esquerda, as outras no centro; células brancas 12px/400 com o traço de cima.
  assert.equal(css(ths()[1]).textAlign,'left');assert.equal(css(d.querySelector('.product-list thead th[data-column="category"]')).textAlign,'center');
  for(const td of linha().children){const c=css(td);assert.deepEqual([c.backgroundColor,c.fontSize,c.fontWeight,c.borderLeftWidth,c.borderTopColor],['rgb(255, 255, 255)','12px','400','0px','rgb(229, 231, 235)']);}
  assert.ok([...linha().children].every(td=>td.matches(mouse)),'a linha inteira com o mouse');
  assert.deepEqual([moldura().borderTopWidth,moldura().borderTopStyle,moldura().borderTopColor,moldura().borderRadius],['0.75px','solid','rgb(229, 231, 235)','4px']);
  // O Layout aceso (pela barra: só Estoque positivo) cheio na cor; a seta (currentColor) junto.
  onlyThese(e.dom,d,'stock',['Positivo']);d.body.click();
  const layout=d.querySelector('[data-bar-menu=layout]');assert.ok(layout.classList.contains('is-filtered'));
  assert.deepEqual([css(layout).backgroundColor,css(layout).color],['var(--tema)','var(--tema-sobre)']);
  assert.equal(css(d.querySelector('[data-catalog-menu=stock]')).backgroundColor,'rgb(255, 255, 255)','o botão do filtro continua branco (quem acende é o Layout)');
  // O estoque à direita no padrão da M-254 (item 8): Entrada e Saída sem o traço, o cabeçalho dele na cor do
  // cabeçalho, 700; a linha com o mouse dele é a regra da M-254, nunca o seletor da M-238.
  e.cell('b019.12.24','stock').querySelector('button.p2-stock').click();await tick(4);
  const lados=[...d.querySelectorAll('.p2-side table.p2-moves thead th.p2-num')];
  assert.deepEqual(lados.map(th=>th.textContent),['Entrada','Saída']);
  for(const el of lados){const c=css(el);assert.deepEqual([c.borderLeftWidth,c.backgroundColor,c.fontWeight],['0px','var(--tema-cabecalho,rgb(229,231,235))','700']);}
  for(const td of d.querySelectorAll('.p2-side table tbody td'))assert.equal(td.matches(mouse),false);
  // A célula aberta (o estoque que está aberto à direita) não muda com o mouse.
  const aberta=e.cell('b019.12.24','stock');assert.ok(aberta.classList.contains('is-open'));assert.equal(aberta.matches(mouse),false);
});

// M-238 (02/12/2026, revisão): o Produto modelo aberto (a caixinha da China) é marcado pelo botão
// (aria-expanded=true, fundo --tema-100), não pelo td. A célula dele também fica de fora da linha com o mouse
// ("célula aberta: nem com o mouse"); sem isso, no Roxo, a célula rgb(228,220,252) e o botão rgb(233,223,249)
// quase se confundem e a marca de aberto some. Fechada a caixinha, a célula volta para a linha com o mouse.
test('M-238: inside DaVinci the cell of the open Produto modelo stays out of the hovered row (the rest of the row still changes); closed, it goes back',async()=>{
 const e=await modeloPage(),d=e.document,w=e.dom.window;
 withRealCss(d);d.documentElement.setAttribute('data-tema','roxo');
 const regra=fs.readFileSync(path.join(assets,'bling-layout.css'),'utf8').match(/\n(:root\[data-tema\] :is\([^)]*\)>tbody>tr[^{]*:hover[^{]*)\{background-color:var\(--tema-cabecalho\)\}/)[1];
 const mouse=regra.replace(':hover','');
 const botao=e.modelo('b002.18'),celula=botao.closest('td'),linha=celula.closest('tr'),outra=e.modelo('b111.24').closest('td');
 assert.ok([...linha.children].every(td=>td.matches(mouse)),'fechada: a linha inteira, o modelo também');
 botao.click();assert.ok(e.pop());assert.equal(botao.getAttribute('aria-expanded'),'true');
 assert.equal(celula.matches(mouse),false,'a célula do modelo aberto não muda com o mouse');
 assert.equal(w.getComputedStyle(celula).backgroundColor,'rgb(255, 255, 255)');
 // A marca de aberto (o botão) fica: a regra dele (o jsdom não abre o "background:var(…)" em cor) casa.
 assert.ok(fs.readFileSync(path.join(assets,'bling-layout.css'),'utf8').includes('\n.p2-grid .p2-modelo[aria-expanded=true]{background:var(--tema-100)}'));
 assert.ok(botao.matches('.p2-grid .p2-modelo[aria-expanded=true]'),'a marca de aberto (o botão) fica');
 assert.ok([...linha.children].filter(td=>td!==celula).every(td=>td.matches(mouse)),'o resto da linha muda');
 assert.equal(outra.matches(mouse),true,'o modelo fechado de outra linha muda com a linha dele');
 botao.click();assert.equal(e.pop(),null);assert.equal(botao.getAttribute('aria-expanded'),'false');
 assert.equal(celula.matches(mouse),true,'fechada, volta para a linha com o mouse');
});

test('Modelo da mala: the bar search still finds the suitcase by the China model, the China colour and the supplier that left the name',async()=>{
 const e=await modeloPage(),d=e.document,dom=e.dom;
 const acha=(texto,esperado,nota)=>{searchFor(dom,d,texto);assert.deepEqual(listed(d),esperado,nota||texto);};
 acha('DTLG014',['b002.18','b002.12.18','x.semresp'],'como o título dizia; o kit, que nunca teve isso no nome, acha pelos dados da mala dele');
 assert.equal(e.nome('b002.18'),'Mala Lisa M2 tamanho 18','a Descrição não diz mais');
 acha('DT-LG014',['b002.18','b002.12.18'],'como a Importação guarda');acha('dt-lg014',['b002.18','b002.12.18']);
 acha('DT17',['b002.18','b002.12.18']);acha('dt13',['x.semresp'],'sem resposta do DaVinci: pelo nome inteiro, como sempre');
 acha('grey blue',['b111.24']);acha('Grey Blue',['b111.24']);acha('ppb810',['b111.24']);acha('PPB810',['b111.24']);
 acha('xs5426',['b039.20']);acha('DT-XS5426',['b039.20']);acha('dtxs5426',['b039.20']);
 // Com espaço no lugar do hífen e hífen no lugar do espaço (o campo guarda "DT-LG014" e "grey blue").
 acha('DT LG014',['b002.18','b002.12.18'],'espaço no lugar do hífen');acha('dt xs5426',['b039.20']);acha('grey-blue',['b111.24'],'hífen no lugar do espaço');acha('DT-Luggage',['b002.18','b002.12.18','b039.20']);
 acha('lg 014',[],'só troca o separador que o campo tem: não inventa outro');
 acha('omaska',['b111.24','bp001'],'o fornecedor');acha('DT Luggage',['b002.18','b002.12.18','b039.20']);acha('dtluggage',['b002.18','b002.12.18','b039.20']);
 acha('lisa m2',['b002.18','b002.12.18','x.semresp']);acha('roxo',['b002.18','b002.12.18'],'a Cor continua achando');
 acha('lap-dt2588',['b117.20'],'mala sem dados da China: o nome inteiro');acha('usm003',[],'o modelo do certificado nunca foi busca');
 acha('',mmCasos.map(c=>c[0]));
});

test('Modelo da mala/M-212: the Excel has Produto modelo, Modelo do certificado, Modelo China and Cor China after "Nome no Bling", and its Descrição leaves what they say',async()=>{
 const e=await excelPage(await modeloPage());
 let file=await e.download();
 assert.deepEqual(file.rows[0],['Código','Descrição','Cor','Condição','Categoria','Tag','Prioridade','Situação','Preço','Estoque','Nome no Bling','Produto modelo','Modelo do certificado','Modelo China','Cor China']);
 assert.deepEqual(file.rows.slice(1).map(r=>r[0]),mmCasos.map(c=>c[0]));
 const linha=sku=>file.rows.find(r=>r[0]===sku);
 // M-212: "Produto modelo" (col. 11) logo antes de "Modelo do certificado" (col. 12), o que as colunas da
 // lista mostram, vazias no lugar do "—" (como a Tag); Modelo China e Cor China depois.
 for(const [sku,nome,cor,modelo,,china,esperado] of mmCasos)
  assert.deepEqual([linha(sku)[1],linha(sku)[2],linha(sku)[10],linha(sku)[11]??null,linha(sku)[12]??null,linha(sku)[13]??null,linha(sku)[14]??null],[esperado,cor||null,nome,modelo,mmCertificado[sku]||null,mmTemChina(china)?china.modelo:null,mmTemChina(china)?china.cor:null],sku);
 assert.deepEqual(linha('b002.18'),['b002.18','Mala Lisa M2 tamanho 18','Roxo',null,null,null,null,'Ativo',1,5,'Mala Lisa M2 tamanho 18 - Roxa (DT - DTLG014 - DT17)','M2 Lisa',null,'DT-LG014','DT17']);
 assert.deepEqual(linha('b111.24').slice(10),[mmNomeOnda,'P7 Onda',null,'ppb810','grey blue'],'como a Importação guarda');
 assert.deepEqual(linha('bp001'),['bp001','Mochila','Bege',null,null,null,null,'Ativo',1,5,'Mochila - Bege',null,null,'mochila','bege'],'sem modelo: as duas colunas vazias');
 assert.deepEqual(linha('dg115.ci'),['dg115.ci','Uranyx A17 Pro Max 12.128','Vermelho',null,null,'.ci',null,'Ativo',1,5,'Uranyx A17 Pro Max 12.128 - Vermelho',null,'USM003'],'celular: só o Modelo do certificado, o que a coluna da lista mostra');
 assert.deepEqual(linha('x.semresp').slice(11),[],'sem resposta do DaVinci: sem Produto modelo e sem o ABS da linha no Modelo do certificado');
 assert.deepEqual(linha('a075'),['a075','Chaveiro Poofy',null,null,null,null,null,'Ativo',1,5,'Chaveiro Poofy'],'acessório: as quatro vazias');
 assert.match(file.files['xl/worksheets/sheet1.xml'],/<col min="12" max="12" width="20" customWidth="1"\/>/);
 assert.match(file.files['xl/worksheets/sheet1.xml'],/<col min="13" max="13" width="22" customWidth="1"\/>/);
 assert.match(file.files['xl/worksheets/sheet1.xml'],/<col min="15" max="15" width="16" customWidth="1"\/>/);
 assert.match(file.files['xl/worksheets/sheet1.xml'],/<c r="I2" s="2"><v>1<\/v><\/c>/,'o formato de dinheiro continua na coluna Preço (I, depois da Prioridade)');
 // As colunas do arquivo não dependem do Layout: sem as colunas dos modelos e sem a Cor na tela, o mesmo arquivo.
 const antes=file.rows;
 e.column('model',false);e.column('produto_modelo',false);e.column('cor',false);
 file=await e.download();assert.deepEqual(file.rows,antes);
});

// Tag de envio pela Condição (30/11/2026): os avulsos e salvados (códigos z criados pela Devolução) não
// têm tag no código e apareciam com "—" na coluna Tag de envio. Agora, sem tag no código, a lista
// mostra "salvado" (Condição com Salvado, também o "Avulso, Salvado") ou "avulso" (só Avulso), sem
// ponto; a tag de verdade continua ganhando. Vale na célula, no Filtrar do Layout, no filtro Tags da
// barra e no Excel. Nada é gravado: o "Alterar em massa › Tag" e a caixa do cadastro seguem só com as
// tags reais. [código, título no Bling, Condições no DaVinci (null = ele não respondeu por esse
// produto), a Tag de envio que a lista mostra].
const tagCasos=[
 ['z2823','Uranyx C2 16.128 - Dourado AVULSO',['Avulso'],'avulso'],
 ['z2817.mala','Mala Lisa M2 tamanho 20 - Cinza AVULSO SALVADO',['Avulso','Salvado'],'salvado'],
 ['zABS-01','Lote ABS zABS-01 - 2 Mala 28 SALVADO',['Salvado'],'salvado'],
 ['z2819.sa','Uranyx C68 Plus 24.512 - Azul AVULSO',['Avulso'],'.sa'],
 ['z2820.sp','Fone Uranyx UFB10 - Branco AVULSO SALVADO',['Avulso','Salvado'],'.sp'],
 ['z2900','Capa lisa',['Novo'],'—'],
 ['z2901','Película de vidro',[],'—'],
 ['z2902','Sem resposta AVULSO',null,'—'],
 ['dg115.ci','Uranyx A17 Pro Max 12.128 - Vermelho',[],'.ci'],
];
const tagOficiais=['.cd','.ci','.pi','.ra','.sa','.sp'];
// O que a lista mostrava antes (e mostra sem a resposta do DaVinci): a tag do código ou "—".
const tagAntes=casos=>casos.map(c=>[c[0],c[3].startsWith('.')?c[3]:'—']);
// lista(body, resposta): no lugar da resposta de sempre do POST /api/produto-regras/lista (uma promessa
// segura a resposta); e.condicoes muda o que o DaVinci guarda (vale na próxima leitura).
async function tagCondPage({casos=tagCasos,lista,beforeOpen}={}){
 const none={cor_id:null,cor:null,condicao_ids:[],margem_min:null,margem_min_herdada:null,centro_custo:null,centro_custo_herdado:null,tem_linha:false,categoria_venda:null,categoria_venda_ativa:null,modelo:null,certificado_numero:null,condicao_resumo:'—',condicao_vigente:false,condicao_piso:null,fotos_count:null,videos_count:null,embalagens_count:null};
 const condicoes=Object.fromEntries(casos.filter(c=>c[2]!==null).map(c=>[c[0],c[2]]));
 const resposta=body=>({body:{produtos:Object.fromEntries(body.produtos.filter(i=>condicoes[i.sku]).map(i=>[i.sku,{...none,sku_base:i.sku,condicao_nomes:condicoes[i.sku]}])),ignorados:body.produtos.filter(i=>!condicoes[i.sku]).map(i=>i.sku),pode_editar:true}});
 const e=await listPage({products:casos.map(([sku,name],i)=>lp(sku,name,{position:100-i})),categories:[],beforeOpen,routes:{
  '/api/produto-regras/lista':lista?body=>lista(body,resposta):resposta,
  '/api/produto-regras/*':(_,call)=>{const sku=decodeURIComponent(call.path.slice('/api/produto-regras/'.length)),nomes=condicoes[sku]||[];return {body:regrasDg115({sku,sku_base:sku,condicao_ids:nomes.map(n=>`K-${n.slice(0,2).toUpperCase()}`),condicao_nomes:nomes})};},
 }});
 e.condicoes=condicoes;
 // M-363: a coluna saiu; a regra continua no filtro Tags da barra e no Excel (productFilterKeys).
 e.tag=sku=>e.dom.window.productFilterKeys({sku},'tag').join(' ').replace('__sem','—');e.tags=()=>casos.map(c=>[c[0],e.tag(c[0])]);
 return e;
}
const tagColunaLigada=win=>win.localStorage.setItem('erp.produtos2.colunas','{"tag":true}');

test('Tag de envio pela Condição: the rule — the real tag first, then Salvado, then Avulso, else "—"; names without accent or case',async()=>{
 const {dom}=await setup(),condicao=dom.window.eval('p2TagCondicao');
 // M-363: a coluna saiu; a regra do filtro Tags e do Excel é esta (a tag do código e, sem ela, a condição).
 const tag=(sku,nomes,tags=tagOficiais)=>dom.window.p2TagOf(sku,tags)||condicao(nomes)||'—';
 // Os exemplos do pedido, com a lista oficial dada (função pura) e com a de Cadastros › Produtos (a padrão).
 for(const tags of [tagOficiais,undefined]){
  assert.equal(tag('z2823',['Avulso'],tags),'avulso','z sem tag + Avulso');
  assert.equal(tag('z2817.mala',['Avulso','Salvado'],tags),'salvado','avulso salvado vai para salvado');
  assert.equal(tag('z2817.mala',['Salvado','Avulso'],tags),'salvado','em qualquer ordem');
  assert.equal(tag('zABS-01',['Salvado'],tags),'salvado');
  assert.equal(tag('z2819.sa',['Avulso'],tags),'.sa','a tag de verdade ganha');
  assert.equal(tag('Z2819.SA',['Avulso','Salvado'],tags),'.sa','também do Salvado, e com o código em maiúsculas');
  assert.equal(tag('z2900',['Novo'],tags),'—','produto Novo sem tag');
  assert.equal(tag('z2901',[],tags),'—','sem condição');
  assert.equal(tag('dg115.ci',[],tags),'.ci');assert.equal(tag('dg105.sp+a001.sp',['Novo'],tags),'.sp');
 }
 for(const vazio of [null,undefined,'','Avulso',{0:'Avulso'}])assert.equal(tag('z2902',vazio,tagOficiais),'—',`sem lista de condições (${JSON.stringify(vazio)})`);
 // O nome da condição: sem acento e sem diferenciar maiúsculas; é o NOME inteiro, não um pedaço dele.
 assert.equal(tag('z1',['AVULSO'],tagOficiais),'avulso');assert.equal(tag('z1',['  salvado '],tagOficiais),'salvado');
 assert.equal(tag('z1',['Avúlso','Novo'],tagOficiais),'avulso');assert.equal(tag('z1',['Novo','SALVÁDO','avulso'],tagOficiais),'salvado');
 assert.equal(tag('z1',['Avulsos'],tagOficiais),'—');assert.equal(tag('z1',['Não salvado'],tagOficiais),'—');assert.equal(tag('z1',[null,7,''],tagOficiais),'—');
 // A lista de tags é a que for dada: com ".us" cadastrada, z2819.us tem tag; sem ela, vale a condição.
 assert.equal(tag('z2819.us',['Avulso'],['.us']),'.us');assert.equal(tag('z2819.us',['Avulso'],['.sp']),'avulso');assert.equal(tag('z2819.us',['Avulso'],[]),'avulso');
 // Escritos sem ponto, para não parecer tag de código; e só a condição (o que os filtros usam).
 assert.deepEqual([condicao(['Avulso']),condicao(['Avulso','Salvado']),condicao(['Novo']),condicao([]),condicao(null)],['avulso','salvado','','','']);
});

test('M-363: the Tag de envio column left the list and the Layout (with its Filtrar) — who had it on keeps the saved choice, the code and the Condição stay as they are',async()=>{
 const e=await tagCondPage({beforeOpen:tagColunaLigada}),d=e.document;
 assert.deepEqual(e.heads(),['','Descrição','Condição','Produto modelo','Cor','Código','Modelo do certificado','Custo','Estoque']);
 assert.equal(e.layout().querySelector('[data-layout-row=tag],[data-layout-column=tag],[data-layout-filter=tag]'),null);
 assert.doesNotMatch(e.layout().textContent,/Tag de envio/);assert.equal(d.querySelector('.product-list .p2-col-tag'),null);
 assert.deepEqual(e.tags(),tagCasos.map(c=>[c[0],c[3]]),'a regra do filtro Tags e do Excel continua');
 assert.equal(e.text('z2823','code'),'z2823');assert.equal(e.text('z2817.mala','code'),'z2817.mala');
 assert.deepEqual(['z2823','z2817.mala','z2819.sa','z2900'].map(s=>e.text(s,'condicao')),['Avulso','Avulso, Salvado','Avulso','Novo']);
 e.column('cor',false);assert.equal(JSON.parse(e.dom.window.localStorage.getItem('erp.produtos2.colunas')).tag,true,'mexer no Layout não apaga a escolha guardada');
 e.layout().querySelector('[data-layout-none]').click();assert.equal(JSON.parse(e.dom.window.localStorage.getItem('erp.produtos2.colunas')).tag,true);
});

test('Tag de envio pela Condição: until the DaVinci answers, the cell shows what it showed (the real tag or "—") and then updates; Atualizar keeps it while it reads again',async()=>{
 const espera=[];
 const e=await tagCondPage({lista:(body,resposta)=>new Promise(ok=>espera.push(()=>ok(resposta(body)))),beforeOpen:tagColunaLigada}),d=e.document;
 assert.equal(espera.length,1,'a lista pediu as condições e a resposta ainda não chegou');
 assert.deepEqual(e.tags(),tagAntes(tagCasos),'primeira etapa: como antes');
 assert.deepEqual(menuLabels(d,'tag'),[...tagOficiais,'Sem tag']);
 espera.shift()();await tick(8);
 assert.deepEqual(e.tags(),tagCasos.map(c=>[c[0],c[3]]),'a resposta chegou: a lista se acerta sozinha');
 assert.deepEqual(menuLabels(d,'tag'),[...tagOficiais,'avulso','salvado','Sem tag']);
 // Atualizar: enquanto relê, fica o que já estava na tela; a resposta nova troca só o que mudou.
 e.condicoes.z2823=['Avulso','Salvado'];e.condicoes.z2900=['Avulso'];
 d.querySelector('#catalog-search [data-products-refresh]').click();await tick(10);
 assert.equal(espera.length,1,'releu');
 assert.deepEqual(e.tags(),tagCasos.map(c=>[c[0],c[3]]),'lendo de novo: nada pisca');
 espera.shift()();await tick(8);
 assert.equal(e.tag('z2823'),'salvado');assert.equal(e.tag('z2900'),'avulso');assert.equal(e.tag('z2819.sa'),'.sa');
 // Sem o DaVinci (fora do ar ou sem permissão): a tag do código ou "—", e nenhuma opção a mais.
 for(const status of [403,503]){
  const off=await tagCondPage({lista:()=>({status,body:{}}),beforeOpen:tagColunaLigada});
  assert.deepEqual(off.tags(),tagAntes(tagCasos),String(status));
  assert.deepEqual(menuLabels(off.document,'tag'),[...tagOficiais,'Sem tag']);
 }
});

test('Tag de envio pela Condição: the Tags filter of the bar adds up with the Condição of the Layout (M-363: the Tag filter left the Layout)',async()=>{
 const e=await tagCondPage(),d=e.document,todos=tagCasos.map(c=>c[0]),so=labels=>onlyThese(e.dom,d,'tag',labels);
 so(['salvado']);
 assert.deepEqual(listed(d),['z2817.mala','zABS-01'],'só os salvados (o z2820.sp tem Salvado, mas a tag dele é .sp)');
 so(['avulso']);assert.deepEqual(listed(d),['z2823']);
 so(['avulso','salvado']);assert.deepEqual(listed(d),['z2823','z2817.mala','zABS-01']);
 so(['Sem tag']);assert.deepEqual(listed(d),['z2900','z2901','z2902'],'só quem não tem tag nem condição Avulso / Salvado');
 so(['.sa','.sp']);assert.deepEqual(listed(d),['z2819.sa','z2820.sp']);
 so(['salvado']);d.body.click();e.only('condicao',['Avulso']);assert.deepEqual(listed(d),['z2817.mala']);
 allOf(d,'tag');d.body.click();e.all('condicao');assert.deepEqual(listed(d),todos);
});

test('Tag de envio pela Condição: the Tags filter of the bar gains "avulso" and "salvado" only when there are such products; "Sem tag" keeps the rest',async()=>{
 const e=await tagCondPage(),d=e.document,dom=e.dom;
 assert.deepEqual(menuLabels(d,'tag'),[...tagOficiais,'avulso','salvado','Sem tag'],'as tags oficiais, as duas a mais e o Sem tag por último');
 assert.ok([...openMenu(d,'tag').querySelectorAll('input[type=checkbox]')].every(i=>i.checked),'tudo marcado: a lista inteira');
 assert.deepEqual(listed(d),tagCasos.map(c=>c[0]));assert.equal(barButton(d,'tag').textContent.trim(),'Tags');
 for(const [labels,expected] of [
  [['salvado'],['z2817.mala','zABS-01']],
  [['avulso'],['z2823']],
  [['Sem tag'],['z2900','z2901','z2902']],
  [['.sa'],['z2819.sa']],
  [['.sp','salvado'],['z2817.mala','zABS-01','z2820.sp']],
 ]){
  onlyThese(dom,d,'tag',labels);
  assert.deepEqual(listed(d),expected,labels.join(' + '));
  assert.equal(barButton(d,'tag').textContent.trim(),`Tags (${labels.length})`);assert.equal(railCount(d),String(expected.length));
  allOf(d,'tag');
 }
 // Limpar = nada passa; com a busca e com o Layout, somam.
 openMenu(d,'tag').querySelector('[data-catalog-none="tag"]').click();assert.deepEqual(listed(d),[]);assert.equal(barButton(d,'tag').textContent.trim(),'Tags (0)');
 onlyThese(dom,d,'tag',['salvado']);searchFor(dom,d,'mala');assert.deepEqual(listed(d),['z2817.mala','zABS-01']);
 searchFor(dom,d,'avulso');assert.deepEqual(listed(d),['z2817.mala'],'a busca pela condição Avulso, dentro dos salvados');
 searchFor(dom,d,'');allOf(d,'tag');
 assert.ok(!d.querySelector('[data-bar-menu=layout]').classList.contains('is-filtered'),'o Tags da barra não acende o Layout');
 // Um avulso e nenhum salvado na lista: "avulso" entra, "salvado" não.
 const so=await tagCondPage({casos:[tagCasos[0],tagCasos[8]]});
 assert.deepEqual(menuLabels(so.document,'tag'),[...tagOficiais,'avulso','Sem tag']);
 onlyThese(so.dom,so.document,'tag',['Sem tag']);assert.deepEqual(listed(so.document),[],'o avulso saiu do Sem tag');
 // Ninguém avulso ou salvado sem tag: o filtro de sempre (a lista oficial + Sem tag).
 const nenhum=await tagCondPage({casos:tagCasos.slice(3)});
 assert.deepEqual(menuLabels(nenhum.document,'tag'),[...tagOficiais,'Sem tag']);
 onlyThese(nenhum.dom,nenhum.document,'tag',['Sem tag']);assert.deepEqual(listed(nenhum.document),['z2900','z2901','z2902']);
});

test('Tag de envio pela Condição: the Excel has "salvado" / "avulso" in the Tag column, and its Tag choice offers them too',async()=>{
 // O `only` do excelPage é o do menu Excel; o do Layout (listPage) fica guardado antes.
 const page=await tagCondPage(),filtrarLayout=page.only,e=await excelPage(page);
 let file=await e.download();
 assert.deepEqual(file.rows[0],['Código','Descrição','Cor','Condição','Categoria','Tag','Prioridade','Situação','Preço','Estoque','Nome no Bling','Produto modelo','Modelo do certificado','Modelo China','Cor China']);
 // A coluna Tag do arquivo: como a da lista, com a célula vazia no lugar do "—" (como sempre foi).
 assert.deepEqual(file.rows.slice(1).map(r=>[r[0],r[5]]),tagCasos.map(c=>[c[0],c[3]==='—'?null:c[3]]));
 assert.deepEqual(file.rows.find(r=>r[0]==='z2817.mala'),['z2817.mala','Mala Lisa M2 tamanho 20 - Cinza',null,'Avulso, Salvado',null,'salvado',null,'Ativo',1,5,'Mala Lisa M2 tamanho 20 - Cinza AVULSO SALVADO']);
 assert.deepEqual(file.rows.find(r=>r[0]==='z2819.sa').slice(3,6),['Avulso',null,'.sa']);
 // "Ou escolha o que baixar": a coluna Tag com as mesmas opções do filtro Tags da barra.
 assert.deepEqual([...e.openExcel().querySelectorAll('[data-excel-column=tag] label')].map(l=>l.textContent.trim()),[...tagOficiais,'avulso','salvado','Sem tag']);
 e.only('tag',['salvado']);file=await e.download();
 assert.deepEqual(file.rows.slice(1).map(r=>[r[0],r[5]]),[['z2817.mala','salvado'],['zABS-01','salvado']]);
 e.only('tag',['avulso','Sem tag']);file=await e.download();
 assert.deepEqual(file.rows.slice(1).map(r=>[r[0],r[5]]),[['z2823','avulso'],['z2900',null],['z2901',null],['z2902',null]]);
 // Não depende da tela: com a lista filtrada, o arquivo é o mesmo.
 const inteiro=(await e.download()).rows;
 filtrarLayout('condicao',['Salvado']);assert.deepEqual(listed(e.document),['z2817.mala','zABS-01','z2820.sp']);
 assert.deepEqual((await e.download()).rows,inteiro);
});

test('Tag de envio pela Condição: "Alterar em massa › Tag" and the Tag de envio box of the cadastro keep only the real tags, and nothing is written',async()=>{
 const e=await tagCondPage({beforeOpen:tagColunaLigada}),d=e.document;
 assert.equal(e.tag('z2823'),'avulso');assert.equal(e.tag('z2817.mala'),'salvado');
 // Alterar em massa › Tag: é troca de CÓDIGO — só a lista oficial, com ou sem itens marcados.
 const abrir=()=>{if(!d.querySelector('[data-bar-menu-box=config]'))d.querySelector('[data-bar-menu=config]').click();return d.querySelector('[data-bar-menu-box=config]');};
 const opcoes=()=>[...abrir().querySelectorAll('[data-bulk-field="tag.value"] option')].map(o=>[o.value,o.textContent]);
 assert.deepEqual(opcoes(),tagOficiais.map(t=>[t,t]));
 d.body.click();e.pick('z2823');e.pick('z2817.mala');
 assert.deepEqual(opcoes(),tagOficiais.map(t=>[t,t]));assert.equal(abrir().querySelector('[data-bulk-field="tag.value"]').value,'.cd');
 assert.doesNotMatch(abrir().textContent,/avulso|salvado/i);
 d.body.click();
 // O cadastro do z2823: Condição Avulso e a caixa Tag de envio com "—", como antes.
 d.querySelector('[data-edit-product="z2823"]').click();await tick(10);
 const caixa=campo=>d.querySelector(`#product-edit-form [data-campo=${campo}] [data-p2-menu]`);
 assert.equal(caixa('condicao').textContent,'Avulso');assert.equal(caixa('tag_envio').textContent,'—');
 d.getElementById('product-edit-cancel').click();await tick(8);
 assert.equal(e.tag('z2823'),'avulso','de volta à lista, igual');
 // Nada gravado: nenhum comando ao ERP e, no DaVinci, só leituras (a lista é um POST de leitura).
 assert.equal(e.requests.length,0);
 assert.deepEqual(e.calls.filter(c=>c.method!=='GET'&&c.path!=='/api/produto-regras/lista').map(c=>[c.method,c.path]),[]);
});

test('M-42/M-254: the stock number opens the product stock on the right, without leaving the list, and says nothing of Bling',async()=>{
 const {dom,document:d,calls}=await p2Page({beforeOpen:tabelaEstoqueLigada,routes:{'/api/erp-local/stock-movements':(_,c)=>({body:{...p2Moves,sku:new URL(c.url,'http://x').searchParams.get('sku'),reserving:[{number:'310420',quantity:'2'},{number:'310401',quantity:'1'}]}})}});
 const side=()=>d.querySelector('.p2-split > .p2-side');
 assert.equal(side().textContent.trim(),'Clique no estoque de um produto para ver os lançamentos');assert.equal(side().querySelector('table'),null);
 d.querySelector('[data-stock-side="dg019.ra"]').click();await tick();
 const moves=calls.filter(c=>c.path==='/api/erp-local/stock-movements');
 assert.deepEqual(moves.map(c=>c.url),['/api/erp-local/stock-movements?sku=dg019.ra&depot='],'depósito vazio = todos');
 assert.ok(d.querySelector('.product-list .p2-split-list table'),'a lista continua à esquerda');assert.equal(d.getElementById('stock-query'),null,'não foi para a tela Estoque');
 assert.equal(d.querySelector('nav [data-page].active').dataset.page,'products');
 assert.ok(d.querySelector('[data-stock-side="dg019.ra"]').closest('td').classList.contains('is-open'),'contorno azul na célula aberta');
 assert.equal(d.querySelectorAll('.p2-stock-cell.is-open').length,1);
 // M-254: sem o nome; a linha da lista fica azul-clara e, com ela à vista, o código não aparece.
 assert.equal(side().querySelector('.p2-side-code'),null);assert.ok(!side().textContent.includes(p2Name),'sem o nome do produto');
 assert.deepEqual([...d.querySelectorAll('.p2-list tbody tr.is-open')].map(tr=>tr.querySelector('[data-product-select]').dataset.productSelect),['dg019.ra']);
 assert.ok(side().querySelector('tr.p2-row-head th .p2-side-actions'),'os botões na linha de 24px');
 assert.deepEqual([...side().querySelectorAll('.p2-side-actions button')].map(b=>[b.textContent,b.disabled,b.classList.contains('is-primary')]),[['Entrada',false,true],['Saída',false,true],['Transferir',false,false]]);
 assert.deepEqual([...side().querySelectorAll('.p2-fact')].map(td=>[td.querySelector('span').textContent,td.querySelector('strong').textContent]),[['Tag de envio','.ra'],['Entradas','220'],['Saídas','122'],['Saldo atual','98'],['Reservado','3'],['Disponível','95']]);
 // As vendas que seguram o Reservado, ao lado dele, cada uma com o V e o número que abre o pedido.
 const held=side().querySelector('.p2-held');
 assert.equal(held.querySelector('.p2-held-label').textContent,'Reservado em');
 assert.deepEqual([...held.querySelectorAll('[data-open-order]')].map(b=>b.dataset.openOrder),['310420','310401']);
 assert.deepEqual([...held.querySelectorAll('.held-item small')].map(e=>e.textContent),['×2']);
 const table=side().querySelector('table.p2-moves');
 assert.deepEqual(cellsOf(table.querySelector('thead tr')),['Data','Entrada','Saída','Observação']);
 assert.deepEqual([...table.querySelectorAll('tbody tr')].map(cellsOf),[
  // 25/11: como o Bling lista — só o que mexe no físico (a reserva fica no quadro Reservado).
  ['24/11/2026 11:44','—','5','Ajuste automático'],
  ['05/11/2026 09:00','10','—','saldo e reserva de abertura'],
 ]);
 const text=side().textContent+[...side().querySelectorAll('[title]')].map(e=>e.title).join(' ');
 assert.doesNotMatch(text,/Bling/);
 for(const gone of [/Preço de Venda|Preço de Compra|Preço de Custo|Origem|Depósito/,/Lançamentos/,/Valores históricos/,/Gerenciar produtos|Saldos por depósito/])assert.doesNotMatch(side().textContent,gone);
 assert.equal(side().querySelector('select,#stock-depot'),null);
 // O state de cada minuto (e o Atualizar) não fecha o painel nem perde o produto: relê os lançamentos.
 await dom.window.eval('refresh()');await tick();
 assert.deepEqual([...side().querySelectorAll('.p2-fact+.p2-fact strong')].map(e=>e.textContent),['220','122','98','3','95']);
 assert.equal(calls.filter(c=>c.path==='/api/erp-local/stock-movements').length,2);
 assert.ok(d.querySelector('[data-stock-side="dg019.ra"]').closest('td').classList.contains('is-open'));
 assert.ok(d.querySelector('[data-stock-side="dg019.ra"]').closest('tr').classList.contains('is-open'));
 // Outro produto troca o da direita (e a linha azul-clara); a tela Estoque do menu continua a de antes.
 d.querySelector('[data-stock-side="dg019.sp"]').click();await tick();
 assert.deepEqual([...d.querySelectorAll('.p2-list tbody tr.is-open')].map(tr=>tr.querySelector('[data-product-select]').dataset.productSelect),['dg019.sp']);
 assert.equal(calls.filter(c=>c.path==='/api/erp-local/stock-movements').at(-1).url,'/api/erp-local/stock-movements?sku=dg019.sp&depot=');
 d.querySelector('nav [data-page=stock]').click();assert.ok(d.getElementById('stock-query'));assert.equal(d.querySelector('.p2-side'),null);
});

// M-130 (28/11/2026): o ERP recusa o SKU que só muda maiúscula/minúscula ou espaço nas pontas
// (duplicate_sku, 409). A tela não decide nada: o "Novo produto" da página Produtos manda o código
// como foi digitado e mostra a recusa do ERP como ela vem, sem reler a lista e sem apagar o que foi digitado.
test('M-130: creating a product with a SKU that only differs in case or spaces shows the ERP refusal "SKU já cadastrado: dg115.ci." and keeps what was typed',async()=>{
 const sent=[];
 const reply={'DG115.CI':'SKU já cadastrado: dg115.ci.',' dg115.ci ':'SKU já cadastrado: dg115.ci.','dg115.ci':'SKU já cadastrado.'};
 const e=await listPage({routes:{'/api/erp-local/commands':body=>{sent.push(body);return {status:409,body:{code:'duplicate_sku',message:reply[body.payload.sku]}};}}}),d=e.document;
 const states=()=>e.called('/api/erp-local/state').length,before=states();
 for(const typed of ['DG115.CI',' dg115.ci ','dg115.ci']){
  const form=d.getElementById('product-form');
  form.querySelector('[name=product_sku]').value=typed;form.querySelector('[name=name]').value='Uranyx A17 Pro Max 12.128 - Vermelho';
  e.submit(form);await tick(6);
  assert.equal(sent.at(-1).kind,'product.create');assert.equal(sent.at(-1).payload.sku,typed,'o código vai como foi digitado');
  const notice=d.getElementById('notice');
  assert.equal(notice.textContent,reply[typed]);assert.ok(notice.classList.contains('error'));assert.equal(notice.hidden,false);
  assert.equal(d.querySelector('#product-form [name=product_sku]').value,typed,'o que foi digitado continua no campo');
 }
 assert.equal(states(),before,'recusado: a lista não é relida');
 assert.deepEqual(listed(d),listOrder,'nenhum produto novo na lista');
});

// M-129 (28/11/2026): só a aparência do quadro do estoque muda (400px, nome em cima e número embaixo,
// título e Observação com reticências; CSS em test_produtos2_visual.py, medido no Chrome). O que ele
// mostra, a ordem das linhas e os botões continuam os de antes.
test('M-129/M-254: the narrower stock panel keeps its rows — the title with the three buttons and no name, the six facts (M-354: Tag de envio first) as name over value, the same moves columns',async()=>{
 const long='Uranyx A18 Pro Max 16.128 - Burgundy com um nome bem comprido que não cabe em 400px';
 const rows=[{sku:'dg109.sp',name:long,kind:'simple',position:2,components:[],price:'1',balances:[{depot:'geral',physical:'48',reserved:'0',available:'48'}],details:{version:1,status:'active'}},{sku:'dg109.ci',name:'Outro lote',kind:'simple',position:1,components:[],price:'1',balances:[{depot:'geral',physical:'1',reserved:'0',available:'1'}],details:{version:1,status:'active'}}];
 const moves={...p2Moves,entries:'52',exits:'4',bling:{reserved:'0',available:'48'},items:[{created_at:'2026-11-24T14:44:00Z',physical_delta:'-1',reserved_delta:'0',reason:'Uma observação bem longa que não cabe na coluna e corta com reticências',kind:'stock.post',depot:'geral',unit_cost:null}]};
 const {document:d}=await p2Page({products:rows,beforeOpen:tabelaEstoqueLigada,routes:{'/api/erp-local/stock-movements':(_,c)=>({body:{...moves,sku:new URL(c.url,'http://x').searchParams.get('sku')}})}});
 const side=()=>d.querySelector('.p2-split > .p2-side');
 assert.equal(side().textContent.trim(),'Clique no estoque de um produto para ver os lançamentos','sem produto: o mesmo conteúdo');
 d.querySelector('[data-stock-side="dg109.sp"]').click();await tick();
 const title=side().querySelector('tr.p2-row-head .p2-side-title');
 // M-254: o nome saiu (nem na dica); a linha à vista na lista: só os três botões.
 assert.deepEqual([...title.children].map(c=>c.className),['p2-side-actions'],'só os botões');
 assert.ok(!side().innerHTML.includes(long),'sem o nome, nem na dica');
 assert.deepEqual([...title.querySelectorAll('.p2-side-actions button')].map(b=>[b.textContent,b.disabled]),[['Entrada',false],['Saída',false],['Transferir',false]]);
 const facts=[...side().querySelectorAll('table.p2-facts td.p2-fact')];
 assert.equal(facts.length,6);assert.equal(facts[0].closest('tr').className,'p2-row');
 assert.deepEqual(facts.map(td=>[...td.querySelector('.p2-fact-box').children].map(c=>[c.tagName,c.textContent])),[
  [['SPAN','Tag de envio'],['STRONG','.sp']],[['SPAN','Entradas'],['STRONG','52']],[['SPAN','Saídas'],['STRONG','4']],[['SPAN','Saldo atual'],['STRONG','48']],[['SPAN','Reservado'],['STRONG','0']],[['SPAN','Disponível'],['STRONG','48']]],'o nome e, depois, o número');
 const table=side().querySelector('table.p2-moves');
 assert.deepEqual([...table.querySelectorAll('col')].map(c=>c.className),['p2-col-date','p2-col-qty','p2-col-qty','']);
 assert.deepEqual([...table.querySelectorAll('tbody tr')].map(cellsOf),[['24/11/2026 11:44','—','1',moves.items[0].reason]],'a Observação inteira no texto (a célula corta na tela)');
});

// M-354 (03/12/2026): o resumo diz, antes de Entradas, de qual Tag de envio ele é (a regra em numero.cjs).
// Aberto pela função do quadro, sem depender do clique na lista (a lista por número deixa de abrir alguns).
test('M-354: the stock summary says the Tag de envio before Entradas — the tag of the code, .cd for luggage without tag, the end outside Cadastros itself, "—" without tag or on a mixed kit',async()=>{
 const p=(sku,category,extra={})=>({sku,name:`Produto ${sku}`,kind:'simple',position:1,components:[],price:'1',balances:[{depot:'geral',physical:'160',reserved:'8',available:'152'}],details:{version:1,status:'active'},category:{id:category},...extra});
 const k=sku=>p(sku,'c2',{kind:'kit',components:sku.split('+').map(c=>({sku:c,quantity:'1'})),balances:[{depot:'geral',physical:'5',reserved:null,available:'5'}]});
 const products=[p('dg054.sp','c1'),p('b025.12','c3'),p('b025.12.cd','c3'),p('z2827.us','c1'),p('z2825','c1'),k('dg054.ci+a003.ci'),k('dg054.ci+a003.sp')];
 const e=await p2Page({products,routes:{
  '/api/produto-cadastros/listas':{body:{categorias:['Mala'],tags_envio:['.cd','.ci','.sp']}},
  '/api/erp-local/stock-movements':(_,c)=>({body:{...p2Moves,entries:'382',exits:'222',bling:null,items:[],sku:new URL(c.url,'http://x').searchParams.get('sku')}}),
 }}),{document:d}=e;await tick(6);
 const resumo=async sku=>{e.dom.window.__erp(`openSideStock(${JSON.stringify(sku)})`);await tick();return [...d.querySelectorAll('.p2-side table.p2-facts tr.p2-row>td')].map(td=>[...td.querySelectorAll('span,strong')].map(x=>x.textContent).join(' ')||td.textContent);};
 const frase='A movimentação ocorre nas peças da composição.';
 assert.deepEqual(await resumo('dg054.sp'),['Tag de envio .sp','Entradas 382','Saídas 222','Saldo atual 160','Reservado 8','Disponível 152']);
 assert.deepEqual([d.querySelectorAll('.p2-side table.p2-facts col').length,d.querySelector('.p2-side table.p2-facts tr.p2-row-head>th').colSpan],[6,6],'a linha dos botões ocupa as seis');
 for(const [sku,tag] of [['b025.12','.cd'],['b025.12.cd','.cd'],['z2827.us','.us'],['z2825','—']])assert.equal((await resumo(sku))[0],`Tag de envio ${tag}`,sku);
 assert.deepEqual(await resumo('dg054.ci+a003.ci'),['Tag de envio .ci',frase]);
 assert.deepEqual(await resumo('dg054.ci+a003.sp'),['Tag de envio —',frase],'kit misto');
 assert.equal(d.querySelector('.p2-side table.p2-facts td.p2-note').colSpan,5);
 // Nenhuma leitura a mais: só os lançamentos de cada código aberto (o kit não tem).
 assert.deepEqual(e.called('/api/erp-local/stock-movements').length,5);assert.equal(e.requests.length,0);
});

test('M-42/M-43/M-44/M-254: kit shows its parts with the three buttons off, and a product without another lot cannot transfer',async()=>{
 const {document:d,calls}=await p2Page({routes:{'/api/erp-local/stock-movements':{body:{...p2Moves,sku:'z2819',items:[]}}}});
 d.querySelector('[data-stock-side="dg019.ra+a001.ra"]').click();await tick();
 const side=d.querySelector('.p2-split > .p2-side');
 assert.equal(calls.filter(c=>c.path==='/api/erp-local/stock-movements').length,0,'kit não tem lançamento próprio');
 assert.match(side.textContent,/A movimentação ocorre nas peças da composição/);
 assert.deepEqual(cellsOf(side.querySelector('table.p2-facts tr.p2-row')),['Tag de envio.ra','A movimentação ocorre nas peças da composição.'],'M-354: a tag do kit ao lado da frase');
 assert.deepEqual([...side.querySelectorAll('table.p2-parts tbody tr')].map(cellsOf),[['dg019.ra','1','Abrir componente'],['a001.sp','1','Abrir componente']]);
 const [include,exit,transfer]=side.querySelectorAll('.p2-side-actions button');
 assert.deepEqual([include,exit,transfer].map(b=>[b.textContent,b.disabled]),[['Entrada',true],['Saída',true],['Transferir',true]]);
 assert.equal(include.closest('.p2-side-tip').title,'Kit não tem estoque próprio: inclua nas peças');
 assert.equal(exit.closest('.p2-side-tip').title,'Kit não tem estoque próprio: dê saída nas peças');
 assert.equal(transfer.closest('.p2-side-tip').title,'Kit não tem estoque próprio: transfira as peças');
 include.click();exit.click();transfer.click();assert.equal(d.querySelector('dialog'),null);
 assert.equal(side.querySelector('.p2-side-code'),null,'o kit aberto pela lista, com a linha à vista: sem o código');
 side.querySelector('[data-stock-side="a001.sp"]').click();await tick();
 // M-254: a peça aberta pelo kit mostra o código (mesmo com a linha dela na lista), sem o nome.
 assert.equal(d.querySelector('.p2-side .p2-side-code').textContent,'a001.sp','o componente abre do lado');
 assert.equal(d.querySelector('.p2-side .p2-side-code').title,'a001.sp');assert.ok(!d.querySelector('.p2-side').textContent.includes('Mala SP'));
 d.querySelector('[data-stock-side="z2819"]').click();await tick();
 assert.equal(d.querySelector('.p2-side .p2-side-code'),null,'aberto pelo número da lista: sem o código');
 const [inc,sai,tra]=d.querySelectorAll('.p2-side .p2-side-actions button');
 assert.equal(inc.disabled,false);assert.equal(sai.disabled,false);assert.equal(tra.disabled,true);
 assert.equal(tra.closest('.p2-side-tip').title,'Não há outro lote deste produto');
 assert.match(d.querySelector('.p2-side table.p2-moves tbody').textContent,/Nenhum lançamento para este produto/);
});

test('M-43/M-254: Entrada posts the entry to DaVinci with an Idempotency-Key, kept only when the same send is repeated',async()=>{
 let fail=true;const replies=[];
 const {dom,document:d,calls,submit}=await p2Page({routes:{
  '/api/erp-local/stock-movements':{body:p2Moves},
  '/api/estoque/entradas':body=>{if(fail){fail=false;return new Error('rede');}replies.push(body);return replies.length===3?{status:422,body:{detail:{code:'kit',message:'Kit não tem estoque próprio: inclua nas peças'}}}:{body:{id:'e1',sku:body.sku,quantidade:body.quantidade,estado:replies.length===1?'ok':'pendente',texto:'Lançando no Bling…'}};},
 }});
 d.querySelector('[data-stock-side="dg019.ra"]').click();await tick();
 d.querySelector('.p2-side [data-stock-include]').click();
 const dialog=d.getElementById('p2-include-dialog');assert.ok(dialog);assert.equal(dialog.getAttribute('role'),'dialog');
 // M-254: o botão Entrada abre a janela de antes: "Entrada de estoque", o código e o saldo (sem o nome) e "Lançar entrada".
 assert.equal(dialog.querySelector('h2').textContent,'Entrada de estoque');
 // M-300: o saldo atual vem ao vivo (GET /api/estoque/disponivel); lendo, "…"; sem a rota, o do painel.
 assert.equal(dialog.querySelector('.p2-dialog-info').textContent,'dg019.ra · saldo atual …');
 assert.deepEqual(calls.filter(c=>c.path==='/api/estoque/disponivel').map(c=>[c.url,c.method]),[['/api/estoque/disponivel?sku=dg019.ra','GET']]);
 await tick();assert.equal(dialog.querySelector('.p2-dialog-info').textContent,'dg019.ra · saldo atual 98');
 assert.deepEqual([...dialog.querySelectorAll('label')].map(l=>l.firstChild.textContent),['Quantidade','Observação']);
 assert.equal(field(dialog,'observacao').placeholder,'ex.: entrada de mercadoria');
 assert.deepEqual([...dialog.querySelectorAll('.form-footer button')].map(b=>b.textContent),['Cancelar','Lançar entrada']);
 const form=dialog.querySelector('form'),posts=()=>calls.filter(c=>c.path==='/api/estoque/entradas');
 for(const bad of ['0','-2','1.5',''])
 {field(form,'quantidade').value=bad;submit(form);await tick();assert.equal(posts().length,0,bad);assert.match(form.querySelector('.p2-dialog-error').textContent,/inteira maior que zero/);}
 field(form,'quantidade').value='10';field(form,'observacao').value='entrada de mercadoria';
 submit(form);await tick();
 assert.equal(posts().length,1);assert.equal(form.querySelector('.p2-dialog-error').textContent,'Pode ter sido gravado: repita o MESMO envio para conferir (nada é lançado duas vezes).');assert.ok(d.getElementById('p2-include-dialog'),'a janela fica para repetir');
 const states=calls.filter(c=>c.path==='/api/erp-local/state').length,history=calls.filter(c=>c.path==='/api/erp-local/stock-movements').length;
 submit(form);await tick(8);
 const [first,second]=posts();
 for(const c of [first,second]){assert.equal(c.method,'POST');assert.equal(c.credentials,'same-origin');assert.equal(c.headers['Content-Type'],'application/json');assert.deepEqual(c.body,{sku:'dg019.ra',quantidade:10,observacao:'entrada de mercadoria'});}
 assert.match(first.headers['Idempotency-Key'],/^[0-9a-f-]{36}$/);
 assert.equal(second.headers['Idempotency-Key'],first.headers['Idempotency-Key'],'o mesmo envio repetido leva a mesma chave');
 assert.equal(d.getElementById('p2-include-dialog'),null);
 // M-300: a faixa sem "O saldo atualiza em alguns minutos."; o /state não é relido (a linha provisória e a
 // rota leve mostram o resto); os lançamentos do painel são relidos (a conferência do lançamento).
 assert.equal(d.getElementById('notice').textContent,'Entrada lançada.');
 assert.equal(calls.filter(c=>c.path==='/api/erp-local/state').length,states,'não relê o state');
 assert.equal(calls.filter(c=>c.path==='/api/erp-local/stock-movements').length,history+1,'relê os lançamentos do painel');
 // Um novo envio igual, de propósito, é outro lançamento: outra chave. Estado pendente mostra o texto.
 d.querySelector('.p2-side [data-stock-include]').click();let again=d.querySelector('#p2-include-form');field(again,'quantidade').value='10';field(again,'observacao').value='entrada de mercadoria';submit(again);await tick(8);
 assert.notEqual(posts()[2].headers['Idempotency-Key'],first.headers['Idempotency-Key']);
 assert.equal(d.getElementById('notice').textContent,'Lançando no Bling…');
 // Recusa do servidor: a mensagem dele, na janela.
 d.querySelector('.p2-side [data-stock-include]').click();again=d.querySelector('#p2-include-form');field(again,'quantidade').value='3';field(again,'observacao').value='';submit(again);await tick(8);
 assert.equal(posts()[3].body.observacao,null);
 assert.equal(again.querySelector('.p2-dialog-error').textContent,'Kit não tem estoque próprio: inclua nas peças');
 assert.ok(dom.window.document.getElementById('p2-include-dialog'));
});

// M-233 (02/12/2026): o "Para" virou "Tag de destino". dg019.ra com as tags iniciais (.cd .ci .pi .ra .sa
// .sp): o próprio (.ra) fora; o lote que podia ir no "Para" (dg019.sp) com o mesmo saldo; o excluído
// (dg019.cd), o inativo (dg019.ci) e o kit (dg019.pi) "não pode receber"; o que não existe (dg019.sa),
// desligado. A conferência e o lançamento com destino (o SKU, como antes) e tag_destino.
test('M-44/M-233: Transferir chooses the destination tag, checks first and posts destino + tag_destino with mesma_numeracao',async()=>{
 let refuse=false;
 const rows=[...p2Rows,
  {sku:'dg019.cd',name:'Excluído CD',kind:'simple',position:11,components:[],price:'1',balances:[],details:{version:1,status:'deleted'},category:{id:'c1'}},
  {sku:'dg019.pi',name:'Kit PI',kind:'kit',position:12,components:[{sku:'dg019.sp',quantity:'1'}],price:'1',balances:[{depot:'geral',physical:'1',reserved:null,available:'1'}],details:{version:1,status:'active'},category:{id:'c2'}}];
 const {document:d,calls,submit,change}=await p2Page({products:rows,routes:{
  '/api/erp-local/stock-movements':{body:p2Moves},
  '/api/estoque/transferencias/conferir':body=>({body:{linhas:body.linhas.map(l=>({...l,erros:refuse?['dg019.ra tem 5 disponível e a transferência pede 10.']:[]}))}}),
  '/api/estoque/transferencias':body=>({body:{id:'t1',numero:7,estado:'andamento',observacao:body.observacao,linhas:[{texto:'Saiu 10 de dg019.ra; entrando em dg019.sp…'}]}}),
 }});
 d.querySelector('[data-stock-side="dg019.ra"]').click();await tick();
 d.querySelector('.p2-side [data-stock-transfer]').click();
 const dialog=d.getElementById('p2-transfer-dialog');assert.equal(dialog.querySelector('h2').textContent,'Transferir estoque');
 assert.doesNotMatch(dialog.textContent,/Só entre produtos simples|Para/,'sem a frase de antes e sem o "Para"');
 assert.equal(dialog.querySelector('.p2-dialog-fixed').textContent,'Dedg019.ra · disponível 95');
 assert.equal(dialog.querySelector('.p2-dialog-fixed strong').textContent,'dg019.ra','só o código em negrito');
 assert.equal(dialog.querySelector('[name=destino]'),null);
 assert.deepEqual([...dialog.querySelectorAll('[name=tag_destino] option')].map(o=>[o.value,o.textContent,o.disabled]),[
  ['','Escolha a tag',false],
  ['.cd','.cd (dg019.cd não pode receber)',true],
  ['.ci','.ci (dg019.ci não pode receber)',true],
  ['.pi','.pi (dg019.pi não pode receber)',true],
  ['.sa','.sa (dg019.sa não existe: copie o produto primeiro)',true],
  ['.sp','.sp (dg019.sp · saldo 57)',false],
 ]);
 assert.deepEqual([...dialog.querySelectorAll('.form-footer button')].map(b=>b.textContent),['Cancelar','Transferir']);
 const form=dialog.querySelector('form'),checks=()=>calls.filter(c=>c.path==='/api/estoque/transferencias/conferir'),posts=()=>calls.filter(c=>c.path==='/api/estoque/transferencias');
 change(field(form,'tag_destino'),'.sp');assert.equal(field(form,'observacao').value,'ra --> sp');
 field(form,'quantidade').value='96';submit(form);await tick();
 assert.equal(checks().length,0);assert.match(form.querySelector('.p2-dialog-error').textContent,/passa do disponível \(95\)/);
 refuse=true;field(form,'quantidade').value='10';submit(form);await tick(8);
 assert.equal(checks().length,1);assert.equal(posts().length,0,'conferência recusou: nada lançado');
 assert.equal(form.querySelector('.p2-dialog-error').textContent,'dg019.ra tem 5 disponível e a transferência pede 10.');
 refuse=false;field(form,'observacao').value='troca de lote';submit(form);await tick(10);
 const linhas=[{origem:'dg019.ra',destino:'dg019.sp',quantidade:10,tag_destino:'.sp'}];
 assert.deepEqual(checks()[1].body,{linhas,mesma_numeracao:true});assert.equal(checks()[1].headers['Idempotency-Key'],undefined);
 assert.equal(posts().length,1);
 const sent=posts()[0];
 assert.deepEqual(sent.body,{linhas,observacao:'troca de lote',mesma_numeracao:true},'texto sem o par vai como foi digitado: o servidor põe o par na frente');
 assert.match(sent.headers['Idempotency-Key'],/^[0-9a-f-]{36}$/);assert.equal(sent.credentials,'same-origin');
 assert.ok(calls.indexOf(checks()[1])<calls.indexOf(sent),'confere antes de lançar');
 assert.equal(d.getElementById('p2-transfer-dialog'),null);
 assert.equal(d.getElementById('notice').textContent,'Transferência lançada. Os saldos atualizam em alguns minutos.');
 assert.ok(calls.slice(calls.indexOf(sent)).some(c=>c.path==='/api/erp-local/state'),'relê o state depois');
});

// M-233 (02/12/2026): o exemplo do pedido. A lista Tag de envio do cadastro (.cd .ci .pi .ra .sp .us, sem a
// .sa: a001.sa não tem tag da lista e fica sem outro lote). a001.cd com 200; a001.sp com saldo 209 e 202
// disponíveis (7 reservados).
const m233Tags=['.us','.sp','.ra','.pi','.ci','.cd'];
const m233Row=(sku,physical,available,extra={})=>({sku,name:`Mala ${sku}`,kind:'simple',position:1,components:[],price:'1',balances:[{depot:'geral',physical:String(physical),reserved:String(physical-available),available:String(available)}],details:{version:1,status:'active'},category:{id:'c3'},...extra});
const m233Rows=()=>[
 m233Row('a001.cd',200,200,{position:9}),m233Row('a001.sp',209,202,{position:8}),m233Row('a001.ci',1000,995,{position:7}),
 m233Row('a001.pi',5,5,{position:6}),m233Row('a001.ra',1,1,{position:5}),m233Row('a001.sa',3,3,{position:4}),
 {sku:'a001.cd+a002.cd',name:'Kit malas',kind:'kit',position:3,components:[{sku:'a001.cd',quantity:'1'},{sku:'a002.cd',quantity:'1'}],price:'2',balances:[{depot:'geral',physical:'2',reserved:null,available:'2'}],details:{version:1,status:'active'},category:{id:'c3'}},
];
async function m233Page({routes={},products=m233Rows()}={}){
 const ctx=await p2Page({products,routes:{
  '/api/produto-cadastros/listas':{body:{categorias:['Mala'],tags_envio:m233Tags}},
  '/api/erp-local/stock-movements':(_,c)=>({body:{...p2Moves,items:[],entries:'0',exits:'0',bling:null,sku:new URL(c.url,'http://x').searchParams.get('sku')}}),
  ...routes,
 }});
 await tick(6);
 const d=ctx.document;
 ctx.open=async(sku='a001.cd')=>{d.querySelector(`[data-stock-side="${sku}"]`).click();await tick();d.querySelector('.p2-side [data-stock-transfer]').click();return d.getElementById('p2-transfer-dialog');};
 ctx.form=()=>d.querySelector('#p2-transfer-form');
 ctx.tag=value=>ctx.change(field(ctx.form(),'tag_destino'),value);
 ctx.type=(name,value)=>{const i=field(ctx.form(),name);i.value=value;i.dispatchEvent(new ctx.dom.window.Event('input',{bubbles:true}));};
 ctx.preview=()=>{const box=ctx.form().querySelector('[data-transfer-preview]');return box.hidden?null:[...box.querySelectorAll('.p2-transfer-row')].map(r=>[r.querySelector('.p2-transfer-what').textContent,r.querySelector('.p2-transfer-balance').textContent]);};
 ctx.error=()=>{const box=ctx.form()?.querySelector('.p2-dialog-error');return !box||box.hidden?'':box.textContent;};
 ctx.estoque=()=>ctx.calls.filter(c=>c.path.startsWith('/api/estoque/'));
 return ctx;
}

test('M-233: the Transferir window in the order asked — De, Tag de destino (A–Z, without the product own tag, .us off), Quantidade, Observação with the note, the hidden box, the admin line',async()=>{
 const ctx=await m233Page(),{document:d}=ctx,dialog=await ctx.open(),form=ctx.form();
 assert.equal(dialog.querySelector('h2').textContent,'Transferir estoque');
 // Nesta ordem: De; Tag de destino; Quantidade; Observação (com a nota embaixo); o quadro; a linha do
 // administrador; a mensagem (escondida); Cancelar e Transferir.
 assert.deepEqual([...form.children].map(e=>e.matches('label')?`label:${e.firstChild.textContent}`:e.className),
  ['p2-dialog-fixed','label:Tag de destino','label:Quantidade','label:Observação','p2-transfer-preview','p2-dialog-info','p2-dialog-error','form-footer']);
 assert.equal(form.querySelector('.p2-dialog-fixed').textContent,'Dea001.cd · disponível 200');
 assert.equal(form.querySelector('.p2-dialog-fixed strong').textContent,'a001.cd');
 assert.equal(field(form,'observacao').closest('label').querySelector('small.p2-transfer-note').textContent,'A observação já vem preenchida com as duas tags; dá para acrescentar texto.');
 assert.equal(form.querySelector('.p2-dialog-info').textContent,'Só administrador transfere.');
 assert.doesNotMatch(dialog.textContent,/Só entre produtos simples|Bling/);
 // As tags do cadastro em A–Z, sem a .cd do produto; .us sem produto, desligada.
 assert.deepEqual([...field(form,'tag_destino').options].map(o=>[o.textContent,o.disabled]),[
  ['Escolha a tag',false],['.ci (a001.ci · saldo 995)',false],['.pi (a001.pi · saldo 5)',false],['.ra (a001.ra · saldo 1)',false],['.sp (a001.sp · saldo 202)',false],['.us (a001.us não existe: copie o produto primeiro)',true]]);
 assert.equal(field(form,'tag_destino').required,false,'sem o aviso do navegador');assert.equal(form.noValidate,true);
 // Ao abrir: "Escolha a tag", quantidade e observação vazias, quadro escondido.
 assert.deepEqual([field(form,'tag_destino').value,field(form,'quantidade').value,field(form,'observacao').value,ctx.preview()],['','','',null]);
 assert.equal(field(form,'observacao').maxLength,500);
 // Escolher a tag preenche o par; o quadro só aparece com quantidade válida e muda enquanto digita.
 ctx.tag('.sp');assert.equal(field(form,'observacao').value,'cd --> sp');assert.equal(ctx.preview(),null,'sem quantidade, sem quadro');
 ctx.type('quantidade','10');
 assert.deepEqual(ctx.preview(),[['a001.cd: saída de 10 · cd --> sp','200 → 190'],['a001.sp: entrada de 10 · cd --> sp','209 → 219']]);
 const box=form.querySelector('[data-transfer-preview]');
 assert.deepEqual([...box.querySelectorAll('.p2-transfer-head > *')].map(e=>e.textContent),['Vai ficar assim','Saldo atual']);
 assert.deepEqual([...box.querySelectorAll('.p2-transfer-what strong')].map(e=>e.textContent),['10','10'],'o 10 em negrito');
 for(const bad of ['0','-1','1.5','201',''])
 {ctx.type('quantidade',bad);assert.equal(ctx.preview(),null,`quantidade ${bad}`);}
 ctx.type('quantidade','12');assert.deepEqual(ctx.preview()[0],['a001.cd: saída de 12 · cd --> sp','200 → 188']);
 // Trocar a tag troca só o par; texto sem o par fica como está (o quadro mostra o que o servidor grava).
 ctx.type('observacao','cd --> sp · urgente');ctx.tag('.ci');
 assert.equal(field(form,'observacao').value,'cd --> ci · urgente');
 assert.deepEqual(ctx.preview(),[['a001.cd: saída de 12 · cd --> ci · urgente','200 → 188'],['a001.ci: entrada de 12 · cd --> ci · urgente','1.000 → 1.012']],'formato 1.000');
 ctx.tag('.sp');assert.equal(field(form,'observacao').value,'cd --> sp · urgente');
 ctx.type('observacao','troca de lote');ctx.tag('.ra');
 assert.equal(field(form,'observacao').value,'troca de lote','sem o par: a tela não mexe');
 assert.deepEqual(ctx.preview()[1],['a001.ra: entrada de 12 · cd --> ra · troca de lote','1 → 13'],'o quadro mostra o que o servidor grava');
 ctx.type('observacao','');ctx.tag('.sp');assert.equal(field(form,'observacao').value,'cd --> sp','vazia: o par de novo');
 // "Escolha a tag" de novo: o quadro some e a observação fica.
 ctx.tag('');assert.equal(ctx.preview(),null);assert.equal(field(form,'observacao').value,'cd --> sp');
 ctx.tag('.sp');assert.ok(ctx.preview());
 // Observação longa: corta com reticências na tela (CSS) e fica inteira na dica.
 const longa=`cd --> sp · ${'conferido na bancada '.repeat(10).trim()}`;ctx.type('observacao',longa);
 assert.equal(box.querySelector('.p2-transfer-what').title,`a001.cd: saída de 12 · ${longa}`);
 // Nada foi enviado antes do Transferir.
 assert.deepEqual(ctx.estoque(),[]);
 // Cancelar fecha sem enviar.
 form.querySelector('[data-dialog-close]').click();assert.equal(d.getElementById('p2-transfer-dialog'),null);assert.deepEqual(ctx.estoque(),[]);
});

test('M-233: Transferir — the messages stay in the window, destino and tag_destino go on both calls, and two clicks send once',async()=>{
 let check=()=>({body:{linhas:[{erros:[]}]}});const gate=deferred();
 const ctx=await m233Page({routes:{
  '/api/estoque/transferencias/conferir':body=>check(body),
  '/api/estoque/transferencias':async body=>{await gate.promise;return {body:{id:'t9',numero:12,estado:'andamento',observacao:body.observacao,linhas:[]}};},
 }});
 const {document:d,submit}=ctx,checks=()=>ctx.called('/api/estoque/transferencias/conferir'),posts=()=>ctx.called('/api/estoque/transferencias');
 const dialog=await ctx.open(),form=ctx.form();
 // Sem tag: a mensagem da tela, embaixo, com a janela aberta (sem o aviso do navegador).
 ctx.type('quantidade','10');submit(form);await tick();
 assert.equal(ctx.error(),'Escolha a tag de destino.');assert.deepEqual(ctx.estoque(),[]);assert.ok(d.getElementById('p2-transfer-dialog'));
 // Quantidade inválida: as mensagens de antes.
 ctx.tag('.sp');ctx.type('quantidade','');submit(form);await tick();
 assert.equal(ctx.error(),'Informe uma quantidade inteira maior que zero.');
 ctx.type('quantidade','201');submit(form);await tick();
 assert.equal(ctx.error(),'A quantidade passa do disponível (200).');
 // Observação que passaria de 500 letras com o par na frente: a recusa do servidor, sem ir até ele.
 ctx.type('quantidade','10');ctx.type('observacao','x'.repeat(495));submit(form);await tick();
 assert.equal(ctx.error(),'A observação pode ter até 500 letras.');assert.deepEqual(ctx.estoque(),[]);
 // Recusa do servidor: a mensagem dele.
 check=body=>({body:{linhas:body.linhas.map(l=>({...l,erros:['a001.sp não pode receber estoque.']}))}});
 ctx.type('observacao','cd --> sp · urgente');submit(form);await tick(8);
 assert.equal(ctx.error(),'a001.sp não pode receber estoque.');assert.equal(posts().length,0);
 // Não administrador: o servidor recusa (403) e a janela diz.
 check=()=>({status:403,body:{detail:{code:'admin_only'}}});
 submit(form);await tick(8);
 assert.equal(ctx.error(),'Só administrador pode fazer isso.');assert.equal(posts().length,0);
 // Agora vai: dois cliques no Transferir = um envio; os botões ficam desligados enquanto envia.
 check=()=>({body:{linhas:[{erros:[]}]}});
 const go=form.querySelector('.form-footer button:not([type=button])');
 go.click();go.click();await tick(6);
 assert.deepEqual([...form.querySelectorAll('.form-footer button')].map(b=>b.disabled),[true,true]);
 assert.equal(checks().length,3);assert.equal(posts().length,1,'um envio só');
 const linhas=[{origem:'a001.cd',destino:'a001.sp',quantidade:10,tag_destino:'.sp'}];
 assert.deepEqual(checks()[2].body,{linhas,mesma_numeracao:true});
 assert.deepEqual(posts()[0].body,{linhas,observacao:'cd --> sp · urgente',mesma_numeracao:true});
 assert.match(posts()[0].headers['Idempotency-Key'],/^[0-9a-f-]{36}$/);
 gate.resolve();await tick(10);
 assert.equal(posts().length,1);assert.equal(d.getElementById('p2-transfer-dialog'),null);
 assert.equal(d.getElementById('notice').textContent,'Transferência lançada. Os saldos atualizam em alguns minutos.');
 assert.equal(dialog.isConnected,false);
});

test('M-233: kit and a product without another lot (a001.sa) keep Transferir off with the tips of before',async()=>{
 const ctx=await m233Page(),{document:d,dom}=ctx;
 const button=()=>d.querySelector('.p2-side [data-stock-transfer]');
 // M-363: a .sa não está em Cadastros: o a001.sa só aparece no Total, que não abre nada (o quadro, por fora da lista).
 assert.equal(d.querySelector('[data-stock-side="a001.sa"]'),null);
 dom.window.eval("openSideStock('a001.sa')");await tick();
 assert.equal(button().disabled,true);assert.equal(button().closest('.p2-side-tip').title,'Não há outro lote deste produto');
 button().click();assert.equal(d.getElementById('p2-transfer-dialog'),null);
 d.querySelector('[data-stock-side="a001.cd+a002.cd"]').click();await tick();
 assert.equal(button().disabled,true);assert.equal(button().closest('.p2-side-tip').title,'Kit não tem estoque próprio: transfira as peças');
 button().click();assert.equal(d.getElementById('p2-transfer-dialog'),null);
 d.querySelector('[data-stock-side="a001.cd"]').click();await tick();
 assert.equal(button().disabled,false);assert.equal(button().closest('.p2-side-tip').title,'');
});

// M-233: o painel dos dois produtos. Cada transferência ligada ao lançamento (transferencias, M-232) é uma
// linha com a observação, sem "V" nem link, na hora em que o lado foi lançado; no mesmo lançamento vêm as
// transferências, as vendas e o resto ("Ajuste automático"), com a mesma soma.
test('M-233: the stock panel shows the transfer observation in place of "Ajuste automático" — 12 = 10 "cd --> sp" + a sale of 2, entry on the other side',async()=>{
 const moves={
  'a001.cd':[
   {created_at:'2026-12-02T14:20:00Z',physical_delta:'-15',reserved_delta:'0',reason:'Espelho do Bling',kind:'bling.mirror',depot:'geral',unit_cost:null,orders:[],transferencias:[{numero:'T13',quantidade:'10',observacao:'cd --> ci · <b>urgente</b>',lancada_em:'2026-12-02T14:18:00+00:00'},{numero:'T14',quantidade:'3',observacao:'cd --> pi',lancada_em:'2026-12-02T14:18:30+00:00'}]},
   {created_at:'2026-12-02T14:12:00Z',physical_delta:'-12',reserved_delta:'-2',reason:'Espelho do Bling',kind:'bling.mirror',depot:'geral',unit_cost:null,orders:[{number:'310500',quantity:'2',shipped_at:'2026-12-02T14:05:00+00:00'}],transferencias:[{numero:'T12',quantidade:'10',observacao:'cd --> sp',lancada_em:'2026-12-02T14:09:14+00:00'}]},
   {created_at:'2026-12-01T12:00:00Z',physical_delta:'-1',reserved_delta:'0',reason:'Espelho do Bling',kind:'bling.mirror',depot:'geral',unit_cost:null,orders:[],transferencias:[]},
   {created_at:'2026-11-05T12:00:00Z',physical_delta:'228',reserved_delta:'0',reason:'saldo e reserva de abertura',kind:'catalog.bootstrap',depot:'geral',unit_cost:'5',orders:[],transferencias:[]},
  ],
  'a001.sp':[
   {created_at:'2026-12-02T14:15:00Z',physical_delta:'10',reserved_delta:'0',reason:'Espelho do Bling',kind:'bling.mirror',depot:'geral',unit_cost:null,orders:[],transferencias:[{numero:'T12',quantidade:'10',observacao:'cd --> sp',lancada_em:'2026-12-02T14:09:16+00:00'}]},
  ],
 };
 const ctx=await m233Page({routes:{'/api/erp-local/stock-movements':(_,c)=>{const sku=new URL(c.url,'http://x').searchParams.get('sku');return {body:{...p2Moves,items:moves[sku]||[],entries:'0',exits:'0',bling:null,sku}};}}});
 const {document:d}=ctx,rows=()=>[...d.querySelectorAll('.p2-side table.p2-moves tbody tr')];
 d.querySelector('[data-stock-side="a001.cd"]').click();await tick();
 // -15 = 10 "cd --> ci" + 3 "cd --> pi" + 2 sem dono; -12 = 10 "cd --> sp" + a venda de 2; o resto como antes.
 assert.deepEqual(rows().map(cellsOf),[
  ['02/12/2026 11:20','—','2','Ajuste automático'],
  ['02/12/2026 11:18','—','3','cd --> pi'],
  ['02/12/2026 11:18','—','10','cd --> ci · <b>urgente</b>'],
  ['02/12/2026 11:09','—','10','cd --> sp'],
  ['02/12/2026 11:05','—','2','V310500'],
  ['01/12/2026 09:00','—','1','Ajuste automático'],
  ['05/11/2026 09:00','228','—','saldo e reserva de abertura'],
 ]);
 const obs=rows().map(r=>r.querySelector('td.p2-obs'));
 // A observação é texto (o < e o > escapados), sem "V" nem link; a venda continua com o V.
 for(const i of [1,2,3]){assert.equal(obs[i].children.length,0,`linha ${i}: só texto`);assert.equal(obs[i].querySelector('button,[data-open-order],.v-badge,b'),null);}
 assert.equal(obs[2].innerHTML,'cd --&gt; ci · &lt;b&gt;urgente&lt;/b&gt;');
 assert.equal(obs[4].querySelector('[data-open-order]').dataset.openOrder,'310500');assert.equal(obs[4].querySelector('.v-badge').textContent,'V');
 assert.doesNotMatch(d.querySelector('.p2-side').textContent,/T1[234]|Bling/,'sem o número da transferência');
 // Os cinco números não mudam.
 assert.deepEqual([...d.querySelectorAll('.p2-side .p2-fact+.p2-fact strong')].map(e=>e.textContent),['0','0','200','0','200']);
 // Do outro lado, a entrada com a mesma observação.
 d.querySelector('[data-stock-side="a001.sp"]').click();await tick();
 assert.deepEqual(rows().map(cellsOf),[['02/12/2026 11:09','10','—','cd --> sp']]);
});

test('M-233: stockLines puts transfers, then sales, then the rest of the same entry, never more than the entry; without transferencias, as before',async()=>{
 const {dom}=await setup({}),lines=items=>JSON.parse(JSON.stringify(dom.window.eval('stockLines')(items).map(l=>[l.physical_delta,l.order,l.transfer,l.created_at])));
 const base={reserved_delta:'0',reason:'Espelho do Bling'};
 assert.deepEqual(lines([{...base,created_at:'2026-12-02T14:12:00Z',physical_delta:'-12.000',orders:[{number:'310500',quantity:'2',shipped_at:'2026-12-02T14:12:00Z'}],transferencias:[{numero:'T12',quantidade:'10',observacao:'cd --> sp',lancada_em:'2026-12-02T14:12:00Z'}]}]),
  [['-10','','cd --> sp','2026-12-02T14:12:00Z'],['-2','310500','','2026-12-02T14:12:00Z']],'na mesma hora: transferência antes da venda');
 // A transferência maior que o lançamento só leva o que ele tem; a venda fica sem unidade.
 assert.deepEqual(lines([{...base,created_at:'2026-12-02T14:12:00Z',physical_delta:'-8',orders:[{number:'310500',quantity:'2'}],transferencias:[{numero:'T12',quantidade:'10',observacao:'cd --> sp'}]}]),
  [['-8','','cd --> sp','2026-12-02T14:12:00Z']]);
 // Entrada: a mesma conta, com sinal positivo; sem a hora do lado, a do lançamento.
 assert.deepEqual(lines([{...base,created_at:'2026-12-02T14:15:00Z',physical_delta:'11',orders:[],transferencias:[{numero:'T12',quantidade:'10',observacao:'cd --> sp',lancada_em:null}]}]),
  [['10','','cd --> sp','2026-12-02T14:15:00Z'],['1','','','2026-12-02T14:15:00Z']]);
 // Sem a chave transferencias (resposta de antes): igual a antes.
 assert.deepEqual(lines([{...base,created_at:'2026-12-02T14:15:00Z',physical_delta:'-3',orders:[{number:'1',quantity:'1',shipped_at:'2026-12-02T14:10:00Z'}]}]),
  [['-2','','','2026-12-02T14:15:00Z'],['-1','1','','2026-12-02T14:10:00Z']]);
});

// M-233: o CSS novo do Transferir usa só cores que o ERP já tinha; a observação longa corta com reticências.
test('M-233: the Transferir box uses only colors the ERP already had and cuts a long observation with an ellipsis',()=>{
 const css=fs.readFileSync(path.join(assets,'bling-layout.css'),'utf8'),plain=css.replace(/\/\*[\s\S]*?\*\//g,'');
 const start=plain.indexOf('.p2-transfer-from{'),end=plain.indexOf('.p2-transfer-balance{');
 assert.ok(start>0&&end>start);
 const block=plain.slice(start,plain.indexOf('}',end)+1);
 for(const color of block.match(/rgb\([^)]*\)|#[0-9a-fA-F]{3,6}\b/g))assert.ok(plain.split(color).length-1>block.split(color).length-1,`cor nova: ${color}`);
 assert.match(block,/\.p2-transfer-what\{[^}]*overflow:hidden;text-overflow:ellipsis;white-space:nowrap/);
 assert.match(block,/\.p2-transfer-preview\{[^}]*border:1px solid rgb\(229,231,235\);[^}]*background:rgb\(249,250,251\)/,'caixa cinza-clara com borda');
 assert.match(block,/\.p2-transfer-preview\[hidden\]\{display:none\}/);
});

test('M-45/M-46/M-47: Configuração applies category, then price, then the tag after the preview, on the right routes',async()=>{
 const confirms=[];
 const {dom,document:d,calls,pick,change}=await p2Page({routes:{
  '/api/erp-local/catalog/bulk-category':body=>({body:{changed:body.skus.length,skipped:[],message:`Categoria alterada em ${body.skus.length} produtos`}}),
  '/api/erp-local/catalog/bulk-price':body=>({body:{changed:body.skus.length,changes:[],replayed:false}}),
  '/api/produtos/trocar-tag/previa':()=>({body:{itens:[{sku:'dg019.ra',novo:'dg019.sa',acao:'alterar',motivo:null},{sku:'z2819',novo:'z2819.sa',acao:'alterar',motivo:null},{sku:'dg019.sp',novo:'dg019.sa',acao:'pular',motivo:'já existe: use Transferir no estoque'}],alterar:2,pular:1}}),
  '/api/produtos/trocar-tag':()=>({body:{itens:[{sku:'dg019.ra',novo:'dg019.sa',estado:'ok',motivo:null},{sku:'z2819',novo:'z2819.sa',estado:'falhou',motivo:'Bling recusou'},{sku:'dg019.sp',novo:'dg019.sa',estado:'pulado',motivo:'já existe: use Transferir no estoque'}],ok:1,pulado:1,falhou:1}}),
 }});
 dom.window.confirm=text=>{confirms.push(text);return true;};
 const open=()=>{if(!d.querySelector('[data-bar-menu-box=config]'))d.querySelector('[data-bar-menu=config]').click();return d.querySelector('[data-bar-menu-box=config]');};
 // Sem seleção: subtítulo pede seleção e o Aplicar fica desligado.
 let box=open();
 assert.equal(box.querySelector('.catalog-bar-menu-title').textContent,'Alterar em massa');
 assert.equal(box.querySelector('[data-bulk-count]').textContent,'Selecione itens na lista');
 assert.equal(box.querySelector('[data-bulk-apply]').disabled,true);
 assert.deepEqual([...box.querySelectorAll('.catalog-bar-bulk > label')].map(l=>l.textContent.trim()),['Categoria','Tag','Preço']);
 assert.ok([...box.querySelectorAll('[data-bulk-on]')].every(i=>!i.checked),'abre sem nada marcado');
 assert.deepEqual([...box.querySelectorAll('[data-bulk-field="category.value"] option')].map(o=>o.textContent),['Acessórios','Celular','Celular Kit','Eletro','Eletro Kit','Insumos','Mala','Mala Kit']);
 assert.deepEqual([...box.querySelectorAll('[data-bulk-field="tag.value"] option')].map(o=>o.textContent),['.cd','.ci','.pi','.ra','.sa','.sp']);
 assert.deepEqual([...box.querySelectorAll('[data-bulk-field="price.action"] option')].map(o=>o.textContent),['Novo preço','Acrescer','Descontar']);
 assert.equal(box.querySelector('[data-bulk-field="price.mode"]').disabled,true,'Novo preço é sempre R$');
 assert.match(box.textContent,/Só muda o que estiver marcado\. Vale para todos os itens selecionados\./);
 d.body.click();assert.equal(d.querySelector('[data-bar-menu-box=config]'),null);
 pick('dg019.ra');pick('z2819');pick('dg019.sp');
 box=open();
 assert.equal(box.querySelector('[data-bulk-count]').textContent,'3 itens selecionados');
 assert.equal(box.querySelector('[data-bulk-apply]').textContent,'Aplicar aos 3 itens');assert.equal(box.querySelector('[data-bulk-apply]').disabled,false);
 change(box.querySelector('[data-bulk-on=category]'),true);change(box.querySelector('[data-bulk-field="category.value"]'),'Celular');
 change(box.querySelector('[data-bulk-on=tag]'),true);change(box.querySelector('[data-bulk-field="tag.value"]'),'.sa');
 change(box.querySelector('[data-bulk-on=price]'),true);change(box.querySelector('[data-bulk-field="price.action"]'),'decrease');
 assert.equal(box.querySelector('[data-bulk-field="price.mode"]').disabled,false);
 change(box.querySelector('[data-bulk-field="price.mode"]'),'percent');
 const amount=box.querySelector('[data-bulk-field="price.amount"]');amount.value='10';amount.dispatchEvent(new dom.window.Event('input',{bubbles:true}));
 // Um redesenho (o state de cada minuto) não perde o que foi escolhido.
 dom.window.eval('render()');box=open();
 assert.ok(box.querySelector('[data-bulk-on=price]').checked);assert.equal(box.querySelector('[data-bulk-field="price.amount"]').value,'10');assert.equal(box.querySelector('[data-bulk-field="price.mode"]').value,'percent');
 const start=calls.length;
 box.querySelector('[data-bulk-apply]').click();await tick(12);
 assert.deepEqual(confirms,['Alterar o preço de 3 códigos: dg019.ra, dg019.sp, z2819?'],'M-363: quantos e quais');
 const mine=calls.slice(start).filter(c=>c.method==='POST'||c.path==='/api/erp-local/state').map(c=>c.path);
 assert.deepEqual(mine,['/api/erp-local/catalog/bulk-category','/api/erp-local/catalog/bulk-price','/api/erp-local/state','/api/produtos/trocar-tag/previa'],'categoria, preço, lista de novo, e a prévia da tag antes de trocar');
 const [category,price,,preview]=calls.slice(start).filter(c=>c.method==='POST'||c.path==='/api/erp-local/state');
 assert.equal(category.headers['X-ERP-Local'],'1');assert.deepEqual(category.body,{skus:['dg019.ra','z2819','dg019.sp'],category:'Celular'});
 assert.equal(price.headers['X-ERP-Local'],'1');assert.match(price.body.operation_key,/^[0-9a-f-]{36}$/);
 assert.deepEqual({...price.body,operation_key:'k'},{skus:['dg019.ra','z2819','dg019.sp'],action:'decrease',mode:'percent',amount:'10',operation_key:'k'});
 assert.equal(preview.credentials,'same-origin');assert.deepEqual(preview.body,{skus:['dg019.ra','z2819','dg019.sp'],tag:'.sa'});
 assert.equal(calls.filter(c=>c.path==='/api/produtos/trocar-tag').length,0,'nada trocado antes da confirmação');
 const dialog=d.getElementById('p2-tag-dialog');
 assert.equal(dialog.querySelector('.p2-tag-summary').textContent,'2 serão alterados, 1 será pulado');
 assert.deepEqual([...dialog.querySelectorAll('.p2-tag-list li')].map(li=>li.textContent),['dg019.ra → dg019.sa','z2819 → z2819.sa','dg019.sp → dg019.sa pulado: já existe: use Transferir no estoque']);
 assert.equal(d.getElementById('notice').textContent,'Categoria alterada em 3 códigos · Preço alterado em 3 códigos');
 dialog.querySelector('[data-tag-confirm]').click();await tick(8);
 const swap=calls.filter(c=>c.path==='/api/produtos/trocar-tag');
 assert.equal(swap.length,1);assert.deepEqual(swap[0].body,{skus:['dg019.ra','z2819','dg019.sp'],tag:'.sa'});assert.match(swap[0].headers['Idempotency-Key'],/^[0-9a-f-]{36}$/);
 assert.equal(dialog.querySelector('h2').textContent,'Resultado da troca de tag');
 assert.deepEqual([...dialog.querySelectorAll('.p2-tag-list li')].map(li=>li.textContent),['dg019.ra → dg019.sa — trocado','z2819 → z2819.sa — falhou: Bling recusou','dg019.sp → dg019.sa — pulado: já existe: use Transferir no estoque']);
 assert.equal(dialog.querySelector('.p2-tag-warning').textContent,'A lista da tela Estoque leva até ~1 hora para mostrar o código novo.');
 const states=calls.filter(c=>c.path==='/api/erp-local/state').length;
 dialog.querySelector('[data-tag-close]').click();await tick(6);
 assert.equal(d.getElementById('p2-tag-dialog'),null);
 assert.equal(calls.filter(c=>c.path==='/api/erp-local/state').length,states+1,'lista e filtros de novo no fim');
 assert.equal(d.getElementById('notice').textContent,'Categoria alterada em 3 códigos · Preço alterado em 3 códigos');
});

test('M-45/M-47: price asks first (cancel sends nothing), Novo preço goes in R$, and a refusal says what already changed',async()=>{
 let answer=false;
 const {dom,document:d,calls,pick,change}=await p2Page({routes:{
  '/api/erp-local/catalog/bulk-category':{status:422,body:{code:'category_unknown',message:'Categoria não existe: Nova'}},
  '/api/erp-local/catalog/bulk-price':{body:{changed:2,changes:[{sku:'dg019.ra',from:'800.00',to:'1234.56'}],replayed:false}},
 }});
 dom.window.confirm=()=>answer;
 pick('dg019.ra');pick('dg019.sp');
 d.querySelector('[data-bar-menu=config]').click();let box=d.querySelector('[data-bar-menu-box=config]');
 change(box.querySelector('[data-bulk-on=price]'),true);
 const amount=box.querySelector('[data-bulk-field="price.amount"]');amount.value='1.234,56';amount.dispatchEvent(new dom.window.Event('input',{bubbles:true}));
 box.querySelector('[data-bulk-apply]').click();await tick();
 // (a leitura das colunas da lista no DaVinci, M-114…M-116, não grava nada: fica fora da conta)
 assert.equal(calls.filter(c=>c.method==='POST'&&c.path!=='/api/produto-regras/lista').length,0,'cancelou: nada enviado');
 answer=true;box=d.querySelector('[data-bar-menu-box=config]');box.querySelector('[data-bulk-apply]').click();await tick(8);
 const price=calls.find(c=>c.path==='/api/erp-local/catalog/bulk-price');
 assert.deepEqual({...price.body,operation_key:'k'},{skus:['dg019.ra','dg019.sp'],action:'set',mode:'value',amount:'1234.56',operation_key:'k'});
 assert.equal(d.getElementById('notice').textContent,'Preço alterado em 2 códigos');
 // Sem nada marcado ou sem valor: avisa e não envia.
 const before=calls.length;
 d.querySelector('[data-bar-menu=config]').click();box=d.querySelector('[data-bar-menu-box=config]');
 box.querySelector('[data-bulk-apply]').click();assert.equal(d.getElementById('notice').textContent,'Marque Categoria, Tag ou Preço.');
 change(box.querySelector('[data-bulk-on=price]'),true);change(box.querySelector('[data-bulk-field="price.action"]'),'increase');box.querySelector('[data-bulk-apply]').click();
 assert.match(d.getElementById('notice').textContent,/Informe o valor do preço/);
 assert.equal(calls.slice(before).filter(c=>c.method==='POST').length,0);
 // O servidor recusa a categoria: a mensagem dele, e o preço não segue.
 change(box.querySelector('[data-bulk-on=price]'),false);change(box.querySelector('[data-bulk-on=category]'),true);
 box.querySelector('[data-bulk-apply]').click();await tick(6);
 assert.equal(d.getElementById('notice').textContent,'Categoria não existe: Nova');assert.ok(d.getElementById('notice').classList.contains('error'));
});

// Revisão de M-40…M-47 (C1/C7…C11): a chave de idempotência vale para UM envio (a mesma janela, até
// 10 minutos), a repetição do Transferir pula a conferência, nada fecha enquanto envia, o 409 "ainda
// rodando" guarda a chave, a falha da releitura não troca o sucesso por erro, e o replay do preço diz
// que já tinha sido aplicado.
const uncertainText='Pode ter sido gravado: repita o MESMO envio para conferir (nada é lançado duas vezes).';
const deferred=()=>{let resolve;const promise=new Promise(r=>{resolve=r;});return {promise,resolve};};
const pendingKeys=dom=>JSON.parse(dom.window.sessionStorage.getItem('erp-davinci-pending')||'{}');
const later=(dom,ms)=>{const now=dom.window.Date.now.bind(dom.window.Date);dom.window.Date.now=()=>now()+ms;};
async function includeSend(ctx,quantidade='1',observacao=''){
 const {document:d,submit}=ctx;
 if(!d.getElementById('p2-include-dialog'))d.querySelector('.p2-side [data-stock-include]').click();
 const form=d.querySelector('#p2-include-form');field(form,'quantidade').value=quantidade;field(form,'observacao').value=observacao;submit(form);await tick(8);return form;
}
// M-233: a janela abre em "Escolha a tag"; aqui vai sempre para a .sp (dg019.ra → dg019.sp).
async function transferSend(ctx,quantidade='10'){
 const {document:d,submit,change}=ctx;
 if(!d.getElementById('p2-transfer-dialog'))d.querySelector('.p2-side [data-stock-transfer]').click();
 const form=d.querySelector('#p2-transfer-form');if(!field(form,'tag_destino').value)change(field(form,'tag_destino'),'.sp');
 field(form,'quantidade').value=quantidade;submit(form);await tick(10);return form;
}

test('C1/C9: Incluir — a chave só volta na repetição do MESMO envio na MESMA janela (aberta não vence; fechada, F5 ou 10 min = nova)',async()=>{
 const replies=[];
 const ctx=await p2Page({routes:{
  '/api/erp-local/stock-movements':{body:p2Moves},
  '/api/estoque/entradas':body=>{const r=replies.shift();return r||{body:{id:'e1',sku:body.sku,quantidade:body.quantidade,estado:'ok',texto:''}};},
 }});
 const {dom,document:d,calls}=ctx,posts=()=>calls.filter(c=>c.path==='/api/estoque/entradas'),key=i=>posts()[i].headers['Idempotency-Key'];
 d.querySelector('[data-stock-side="dg019.ra"]').click();await tick();
 // Sem resposta: o texto novo, e a chave guardada com a hora e a janela.
 replies.push(new Error('rede'));let form=await includeSend(ctx);
 assert.equal(form.querySelector('.p2-dialog-error').textContent,uncertainText);
 let saved=Object.values(pendingKeys(dom));
 assert.equal(saved.length,1);assert.equal(saved[0].key,key(0));assert.equal(saved[0].scope,d.getElementById('p2-include-dialog').dataset.idemScope);
 assert.ok(Math.abs(saved[0].at-Date.now())<5000,'guarda a hora');
 // Fechar a janela descarta a chave: a mesma inclusão numa janela nova sai com chave NOVA.
 d.querySelector('#p2-include-form [data-dialog-close]').click();
 assert.equal(d.getElementById('p2-include-dialog'),null);assert.deepEqual(pendingKeys(dom),{});
 replies.push({status:502,body:null});form=await includeSend(ctx);
 assert.notEqual(key(1),key(0),'janela nova = chave nova');
 assert.equal(form.querySelector('.p2-dialog-error').textContent,uncertainText,'5xx sem detalhe: pode ter sido gravado');
 // Repetição logo depois, na mesma janela: a MESMA chave; com resposta, a chave é descartada.
 await includeSend(ctx);
 assert.equal(key(2),key(1),'mesma janela, mesmo envio = mesma chave');
 assert.equal(d.getElementById('notice').textContent,'Entrada lançada.');
 assert.deepEqual(pendingKeys(dom),{});
 // Sem resposta e a repetição só 10 minutos depois, com a MESMA janela ainda aberta (ela diz
 // "repita o MESMO envio"): a MESMA chave — o servidor devolve o envio de antes ou diz o que houve.
 replies.push(new Error('rede'));await includeSend(ctx,'1','');
 later(dom,10*60*1000+1);
 await includeSend(ctx,'1','');
 assert.equal(key(4),key(3),'janela aberta: a repetição usa a mesma chave mesmo depois de 10 minutos');
 // Abrir uma janela nova (sem Cancelar) também descarta a chave da anterior.
 replies.push(new Error('rede'));await includeSend(ctx,'2','');
 assert.equal(Object.keys(pendingKeys(dom)).length,1);
 d.querySelector('.p2-side [data-stock-include]').click();
 assert.deepEqual(pendingKeys(dom),{},'abriu outra janela: a chave da anterior some');
 await includeSend(ctx,'2','');
 assert.notEqual(key(6),key(5));
});

test('C7: Transferir — repetir depois de ficar sem resposta pula a conferência e reenvia com a mesma chave',async()=>{
 let refuse=false;const replies=[];
 const ctx=await p2Page({routes:{
  '/api/erp-local/stock-movements':{body:p2Moves},
  // Depois do 1º envio (que já baixou a origem), a conferência recusaria pelo saldo.
  '/api/estoque/transferencias/conferir':body=>({body:{linhas:body.linhas.map(l=>({...l,erros:refuse?['dg019.ra tem 85 disponível no Bling e a transferência pede 10.']:[]}))}}),
  '/api/estoque/transferencias':body=>replies.shift()||{body:{id:'t1',numero:7,estado:'ok',observacao:body.observacao,linhas:[]}},
 }});
 const {dom,document:d,calls}=ctx,posts=()=>calls.filter(c=>c.path==='/api/estoque/transferencias'),checks=()=>calls.filter(c=>c.path==='/api/estoque/transferencias/conferir');
 d.querySelector('[data-stock-side="dg019.ra"]').click();await tick();
 replies.push(new Error('rede'));let form=await transferSend(ctx);
 assert.equal(checks().length,1);assert.equal(posts().length,1);
 assert.equal(form.querySelector('.p2-dialog-error').textContent,uncertainText);
 // A repetição do MESMO envio: sem /conferir (que agora recusaria), direto com a mesma chave; o
 // servidor devolve a transferência original.
 refuse=true;form=await transferSend(ctx);
 assert.equal(checks().length,1,'não confere de novo');
 assert.equal(posts().length,2);assert.equal(posts()[1].headers['Idempotency-Key'],posts()[0].headers['Idempotency-Key']);
 assert.deepEqual(posts()[1].body,posts()[0].body);
 assert.equal(d.getElementById('p2-transfer-dialog'),null);
 assert.equal(d.getElementById('notice').textContent,'Transferência lançada. Os saldos atualizam em alguns minutos.');
 assert.deepEqual(pendingKeys(dom),{});
 // Envio novo (outra janela) com os mesmos dados: passa pela conferência, que recusa pelo saldo.
 await transferSend(ctx,'10');
 assert.equal(checks().length,2);assert.equal(posts().length,2,'a conferência recusou: nada lançado');
 assert.equal(d.querySelector('#p2-transfer-form .p2-dialog-error').textContent,'dg019.ra tem 85 disponível no Bling e a transferência pede 10.');
 // Sem resposta com 5; a repetição com OUTRA quantidade é outro envio: confere de novo, chave nova.
 refuse=false;replies.push(new Error('rede'));await transferSend(ctx,'5');
 assert.equal(checks().length,3);assert.equal(posts().length,3);
 await transferSend(ctx,'4');
 assert.equal(checks().length,4,'quantidade diferente = outro envio: confere');
 assert.notEqual(posts()[3].headers['Idempotency-Key'],posts()[2].headers['Idempotency-Key']);
});

test('C8: enquanto lança, Cancelar desligado, ESC não fecha e o botão diz Lançando…; se a janela sumir, o resultado vai para a faixa',async()=>{
 let gate=deferred();
 const ctx=await p2Page({routes:{
  '/api/erp-local/stock-movements':{body:p2Moves},
  '/api/estoque/entradas':async body=>{await gate.promise;return {body:{id:'e1',sku:body.sku,quantidade:body.quantidade,estado:'ok',texto:''}};},
  '/api/estoque/transferencias/conferir':body=>({body:{linhas:body.linhas.map(l=>({...l,erros:[]}))}}),
  '/api/estoque/transferencias':async()=>{await gate.promise;return {status:422,body:{detail:{code:'transferencia_invalida',linhas:[{erros:['dg019.sp está inativo.']}]}}};},
 }});
 const {dom,document:d,calls,submit}=ctx,states=()=>calls.filter(c=>c.path==='/api/erp-local/state').length;
 d.querySelector('[data-stock-side="dg019.ra"]').click();await tick();
 d.querySelector('.p2-side [data-stock-include]').click();
 let dialog=d.getElementById('p2-include-dialog'),form=dialog.querySelector('form');
 let esc=new dom.window.Event('cancel',{cancelable:true});dialog.dispatchEvent(esc);
 assert.equal(esc.defaultPrevented,false,'sem envio, o ESC fecha como sempre');
 field(form,'quantidade').value='2';submit(form);await tick(4);
 const [cancel,go]=dialog.querySelectorAll('.form-footer button');
 assert.deepEqual([cancel.disabled,go.disabled,go.textContent],[true,true,'Lançando…']);
 cancel.click();assert.ok(d.getElementById('p2-include-dialog'),'Cancelar desligado não fecha');
 esc=new dom.window.Event('cancel',{cancelable:true});dialog.dispatchEvent(esc);
 assert.equal(esc.defaultPrevented,true,'ESC bloqueado durante o envio');assert.ok(d.getElementById('p2-include-dialog'));
 gate.resolve();await tick(8);
 assert.equal(d.getElementById('p2-include-dialog'),null);
 assert.equal(d.getElementById('notice').textContent,'Entrada lançada.');
 // Transferir: o navegador fecha a janela mesmo assim (2º ESC). A recusa chega depois: vai para a
 // faixa de aviso e a lista é relida.
 gate=deferred();
 d.querySelector('.p2-side [data-stock-transfer]').click();dialog=d.getElementById('p2-transfer-dialog');form=dialog.querySelector('form');
 ctx.change(field(form,'tag_destino'),'.sp');field(form,'quantidade').value='10';submit(form);await tick(6);
 assert.equal(dialog.querySelector('[data-dialog-close]').disabled,true);assert.equal(dialog.querySelector('.form-footer button:not([type=button])').textContent,'Lançando…');
 dialog.dispatchEvent(new dom.window.Event('close'));
 assert.equal(d.getElementById('p2-transfer-dialog'),null);
 const before=states();
 gate.resolve();await tick(8);
 assert.equal(d.getElementById('notice').textContent,'dg019.sp está inativo.');assert.ok(d.getElementById('notice').classList.contains('error'));
 assert.equal(states(),before+1,'relê a lista');
 // Sem resposta com a janela já fechada: não pede para repetir (a janela nova teria outra chave).
 gate=deferred();
 d.querySelector('.p2-side [data-stock-include]').click();dialog=d.getElementById('p2-include-dialog');form=dialog.querySelector('form');
 let sent=0;const plain=dom.window.fetch;dom.window.fetch=async(url,o)=>String(url)==='/api/estoque/entradas'?(sent+=1,await gate.promise,Promise.reject(new Error('rede'))):plain(url,o);
 field(form,'quantidade').value='3';submit(form);await tick(4);
 dialog.dispatchEvent(new dom.window.Event('close'));
 // Janela nova enquanto o envio anterior ainda roda: espera, e diz por quê (nada sai).
 assert.equal(sent,1);
 d.querySelector('.p2-side [data-stock-include]').click();const next=d.querySelector('#p2-include-form');field(next,'quantidade').value='3';submit(next);await tick(4);
 assert.equal(next.querySelector('.p2-dialog-error').textContent,'Espere: o envio anterior ainda não terminou.');
 assert.equal(sent,1,'nada sai enquanto o anterior roda');
 next.querySelector('[data-dialog-close]').click();
 gate.resolve();await tick(8);
 assert.match(d.getElementById('notice').textContent,/^Pode ter sido gravado \(a janela foi fechada durante o envio\): confira os lançamentos antes de lançar de novo\.$/);
});

async function tagPage(replies){
 const ctx=await p2Page({routes:{
  '/api/produtos/trocar-tag/previa':()=>({body:{itens:[{sku:'dg019.ra',novo:'dg019.sa',acao:'alterar',motivo:null}],alterar:1,pular:0}}),
  '/api/produtos/trocar-tag':async()=>{const r=replies.shift();return typeof r==='function'?r():r;},
 }});
 ctx.pick('dg019.ra');
 ctx.openTag=async()=>{
  const d=ctx.document;if(!d.querySelector('[data-bar-menu-box=config]'))d.querySelector('[data-bar-menu=config]').click();
  const box=d.querySelector('[data-bar-menu-box=config]');ctx.change(box.querySelector('[data-bulk-on=tag]'),true);ctx.change(box.querySelector('[data-bulk-field="tag.value"]'),'.sa');
  box.querySelector('[data-bulk-apply]').click();await tick(8);return d.getElementById('p2-tag-dialog');
 };
 ctx.swaps=()=>ctx.calls.filter(c=>c.path==='/api/produtos/trocar-tag');
 return ctx;
}
const tagDone={body:{itens:[{sku:'dg019.ra',novo:'dg019.sa',estado:'ok',motivo:null}],ok:1,pulado:0,falhou:0}};

test('C8/C10: Trocar a tag — Trocando… sem Cancelar nem ESC; 409 em_andamento guarda a chave e a repetição recebe a troca original',async()=>{
 const gate=deferred(),replies=[async()=>{await gate.promise;return {status:409,body:{detail:{code:'em_andamento',message:'Esta troca ainda está rodando. Espere terminar.'}}};},tagDone];
 const ctx=await tagPage(replies),{dom,document:d,swaps}=ctx;
 const dialog=await ctx.openTag(),confirmButton=dialog.querySelector('[data-tag-confirm]'),cancel=dialog.querySelector('[data-tag-cancel]');
 confirmButton.click();await tick(4);
 assert.deepEqual([confirmButton.disabled,confirmButton.textContent,cancel.disabled],[true,'Trocando…',true]);
 cancel.click();assert.ok(d.getElementById('p2-tag-dialog'),'Cancelar desligado');
 const esc=new dom.window.Event('cancel',{cancelable:true});dialog.dispatchEvent(esc);assert.equal(esc.defaultPrevented,true);
 gate.resolve();await tick(8);
 assert.equal(dialog.querySelector('.p2-dialog-error').textContent,'Esta troca ainda está rodando. Espere terminar.');
 assert.deepEqual([confirmButton.disabled,confirmButton.textContent,cancel.disabled],[false,'Trocar 1 código',false]);
 assert.equal(Object.keys(pendingKeys(dom)).length,1,'409 em_andamento: a chave fica');
 confirmButton.click();await tick(8);
 assert.equal(swaps().length,2);assert.equal(swaps()[1].headers['Idempotency-Key'],swaps()[0].headers['Idempotency-Key'],'a repetição recebe a troca original');
 assert.equal(dialog.querySelector('h2').textContent,'Resultado da troca de tag');assert.deepEqual(pendingKeys(dom),{});
});

test('C10: recusa definitiva descarta a chave; "chave usada com outros dados" a mantém; janela que some mostra o resultado na faixa',async()=>{
 const gate=deferred(),replies=[
  {status:422,body:{detail:{code:'tag',message:'A tag precisa estar na lista Tag de envio.'}}},tagDone,
  {status:409,body:{detail:{code:'idempotency_conflito',message:'Esta janela já aplicou outra troca. Feche e abra de novo.'}}},
  async()=>{await gate.promise;return {body:{itens:[{sku:'dg019.ra',novo:'dg019.sa',estado:'falhou',motivo:'Bling recusou'}],ok:0,pulado:0,falhou:1}};},
 ];
 const ctx=await tagPage(replies),{dom,document:d,calls,swaps}=ctx;
 let dialog=await ctx.openTag();
 dialog.querySelector('[data-tag-confirm]').click();await tick(8);
 assert.equal(dialog.querySelector('.p2-dialog-error').textContent,'A tag precisa estar na lista Tag de envio.');
 assert.deepEqual(pendingKeys(dom),{},'recusa definitiva: chave descartada');
 dialog.querySelector('[data-tag-confirm]').click();await tick(8);
 assert.notEqual(swaps()[1].headers['Idempotency-Key'],swaps()[0].headers['Idempotency-Key']);
 dialog.querySelector('[data-tag-close]').click();await tick(8);
 // Conflito de chave: avisa (a mensagem do servidor) e a chave fica — repetir não vira troca nova.
 dialog=await ctx.openTag();
 dialog.querySelector('[data-tag-confirm]').click();await tick(8);
 assert.equal(dialog.querySelector('.p2-dialog-error').textContent,'Esta janela já aplicou outra troca. Feche e abra de novo.');
 assert.equal(Object.keys(pendingKeys(dom)).length,1);
 // A janela some durante a troca (2º ESC): o resultado chega na faixa de aviso e a lista é relida.
 const states=calls.filter(c=>c.path==='/api/erp-local/state').length;
 dialog.querySelector('[data-tag-confirm]').click();await tick(4);
 assert.equal(swaps()[3].headers['Idempotency-Key'],swaps()[2].headers['Idempotency-Key']);
 dialog.dispatchEvent(new dom.window.Event('close'));assert.equal(d.getElementById('p2-tag-dialog'),null);
 assert.deepEqual(pendingKeys(dom),{},'fechou a janela: a chave some');
 gate.resolve();await tick(10);
 assert.equal(d.getElementById('notice').textContent,'Troca de tag: 0 alterados · 0 pulados · 1 com falha (dg019.ra: Bling recusou)');
 assert.ok(d.getElementById('notice').classList.contains('error'));
 assert.equal(calls.filter(c=>c.path==='/api/erp-local/state').length,states+1,'relê a lista');
});

test('C11: depois de lançar, a falha ao reler a lista não troca a mensagem do lançamento por erro',async()=>{
 let failState=false;
 const ctx=await p2Page({routes:{
  '/api/erp-local/stock-movements':{body:p2Moves},
  '/api/estoque/entradas':body=>({body:{id:'e1',sku:body.sku,quantidade:body.quantidade,estado:'ok',texto:''}}),
  '/api/estoque/transferencias/conferir':body=>({body:{linhas:body.linhas.map(l=>({...l,erros:[]}))}}),
  '/api/estoque/transferencias':()=>({body:{id:'t1',numero:7,estado:'andamento',linhas:[]}}),
 }});
 const {dom,document:d}=ctx,plain=dom.window.fetch;
 dom.window.fetch=async(url,o)=>failState&&String(url)==='/api/erp-local/state'?{ok:false,status:502,json:async()=>({})}:plain(url,o);
 d.querySelector('[data-stock-side="dg019.ra"]').click();await tick();
 // M-300: a entrada ok não relê mais o /state (a linha provisória e a rota leve): a faixa é só a dela.
 failState=true;await includeSend(ctx,'10');
 const notice=d.getElementById('notice');
 assert.equal(notice.textContent,'Entrada lançada.');
 assert.equal(notice.classList.contains('error'),false);
 await transferSend(ctx,'10');
 assert.equal(notice.textContent,'Transferência lançada. Os saldos atualizam em alguns minutos. A lista atualiza em seguida.');
 assert.equal(notice.classList.contains('error'),false);
 failState=false;await includeSend(ctx,'1');
 assert.equal(notice.textContent,'Entrada lançada.');
});

// M-254 (02/12/2026): no painel de estoque, Entrada e Saída no lugar do Incluir (na cor do tema) e o
// Transferir, os três numa linha; sem o nome do produto: a linha da lista fica azul-clara e o código só
// aparece quando a linha não está à vista (página, busca, filtro) ou quando a peça veio do kit. A Saída
// chama POST /api/estoque/saidas (M-252), aqui respondida pelos testes; os lançamentos manuais
// (/stock-movements › manuais, M-253) mostram quem lançou.
const m254Moves=(_,c)=>({body:{...p2Moves,sku:new URL(c.url,'http://x').searchParams.get('sku')}});
const m254OpenRows=d=>[...d.querySelectorAll('.p2-list tbody tr.is-open')].map(tr=>tr.querySelector('[data-product-select]').dataset.productSelect);
test('M-254: Entrada and Saída in place of Incluir, then Transferir, in one row; no name; the list row turns light blue and the code shows only when the row is off the list (search, filter) or the piece came from the kit',async()=>{
 const {dom,document:d}=await p2Page({beforeOpen:tabelaEstoqueLigada,routes:{'/api/erp-local/stock-movements':m254Moves}});
 const side=()=>d.querySelector('.p2-split > .p2-side'),code=()=>side().querySelector('.p2-side-code');
 assert.deepEqual(m254OpenRows(d),[],'sem produto no painel: nenhuma linha azul-clara');
 d.querySelector('[data-stock-side="dg019.ra"]').click();await tick();
 const title=side().querySelector('tr.p2-row-head .p2-side-title');
 assert.deepEqual([...title.querySelectorAll('.p2-side-actions > .p2-side-tip > button')].map(b=>[b.textContent,b.className,Object.keys(b.dataset)[0],b.disabled]),[
  ['Entrada','p2-side-button is-primary','stockInclude',false],['Saída','p2-side-button is-primary','stockSaida',false],['Transferir','p2-side-button','stockTransfer',false]]);
 assert.equal(code(),null);assert.ok(!side().innerHTML.includes(p2Name),'o nome saiu (nem na dica)');
 assert.deepEqual(m254OpenRows(d),['dg019.ra'],'a linha aberta fica azul-clara');
 assert.ok(d.querySelector('[data-stock-side="dg019.ra"]').closest('td').classList.contains('is-open'),'a célula mantém o contorno');
 // Busca que tira a linha da lista: o código à esquerda dos botões (inteiro na dica); volta a busca, some.
 searchFor(dom,d,'dg019.sp');await tick();
 assert.deepEqual(listed(d),['dg019.sp']);assert.deepEqual(m254OpenRows(d),[]);
 assert.deepEqual([...side().querySelector('.p2-side-title').children].map(c=>c.className),['p2-side-code','p2-side-actions'],'o código à esquerda dos botões');
 assert.deepEqual([code().textContent,code().title],['dg019.ra','dg019.ra']);
 assert.ok(!side().innerHTML.includes(p2Name));
 searchFor(dom,d,'');await tick();
 assert.equal(code(),null);assert.deepEqual(m254OpenRows(d),['dg019.ra']);
 // Filtro que tira a linha (Situação: só Inativo): o código de novo; todas marcadas, some.
 onlyThese(dom,d,'situation',['Inativo']);await tick();
 assert.deepEqual(listed(d),['dg019.ci']);assert.equal(code().textContent,'dg019.ra');
 allOf(d,'situation');await tick();
 assert.equal(code(),null);assert.deepEqual(m254OpenRows(d),['dg019.ra']);
 // Outro produto: a linha azul-clara passa para ele (só uma).
 d.querySelector('[data-stock-side="dg019.sp"]').click();await tick();
 assert.deepEqual(m254OpenRows(d),['dg019.sp']);assert.equal(code(),null);
 // A peça aberta pelo kit: o código aparece, mesmo com a linha dela à vista e azul-clara.
 d.querySelector('[data-stock-side="dg019.ra+a001.ra"]').click();await tick();
 assert.equal(code(),null,'o kit aberto pela lista');assert.deepEqual(m254OpenRows(d),['dg019.ra+a001.ra']);
 side().querySelector('[data-stock-side="a001.sp"]').click();await tick();
 assert.equal(code().textContent,'a001.sp');assert.deepEqual(m254OpenRows(d),['a001.sp']);
 // O state de cada minuto não perde nada disso.
 await dom.window.eval('refresh()');await tick();
 assert.equal(code().textContent,'a001.sp');assert.deepEqual(m254OpenRows(d),['a001.sp']);
 // De novo pelo número da lista: sem o código.
 d.querySelector('.p2-list [data-stock-side="a001.sp"]').click();await tick();
 assert.equal(code(),null);
 assert.doesNotMatch(side().textContent+[...side().querySelectorAll('[title]')].map(e=>e.title).join(' '),/Bling|Incluir/);
});

test('M-254: the code shows when the open row went to another page, and leaves when it comes back',async()=>{
 const rows=Array.from({length:101},(_,i)=>({sku:`pg${String(i).padStart(3,'0')}`,name:`Produto ${i}`,kind:'simple',position:200-i,components:[],price:'1',balances:[{depot:'geral',physical:'1',reserved:'0',available:'1'}],details:{version:0,status:'active'},category:{id:'c1'}}));
 const {document:d}=await p2Page({products:rows,beforeOpen:tabelaEstoqueLigada,routes:{'/api/erp-local/stock-movements':m254Moves}});
 const first=listed(d)[0],code=()=>d.querySelector('.p2-side .p2-side-code');
 assert.equal(listed(d).length,100);
 d.querySelector(`[data-stock-side="${first}"]`).click();await tick();
 assert.equal(code(),null);assert.deepEqual(m254OpenRows(d),[first]);
 d.querySelector('.p2-pager [data-catalog-offset="100"]').click();await tick();
 assert.equal(listed(d).length,1);assert.ok(!listed(d).includes(first));
 assert.equal(code().textContent,first,'outra página: o código');assert.deepEqual(m254OpenRows(d),[]);
 d.querySelector('.p2-pager [data-catalog-offset="0"]').click();await tick();
 assert.equal(code(),null);assert.deepEqual(m254OpenRows(d),[first]);
});

test('M-254: the Saída window — Saída de estoque, code · disponível, the example, Lançar saída; opening sends nothing; the screen never blocks by the available and shows the server refusal',async()=>{
 const replies=[];
 const ctx=await p2Page({routes:{
  '/api/erp-local/stock-movements':{body:p2Moves},
  '/api/estoque/saidas':body=>replies.shift()||{body:{id:'s1',sku:body.sku,quantidade:body.quantidade,estado:'ok',texto:'Saída lançada.'}},
 }});
 const {document:d,calls,submit}=ctx,posts=()=>calls.filter(c=>c.path==='/api/estoque/saidas');
 d.querySelector('[data-stock-side="dg019.ra"]').click();await tick();
 d.querySelector('.p2-side [data-stock-saida]').click();
 const dialog=d.getElementById('p2-saida-dialog');assert.ok(dialog);
 assert.deepEqual([dialog.getAttribute('role'),dialog.getAttribute('aria-label'),dialog.querySelector('h2').textContent],['dialog','Saída de estoque','Saída de estoque']);
 // M-300: o disponível vem ao vivo (GET /api/estoque/disponivel); lendo, "…"; sem a rota, o do painel.
 assert.equal(dialog.querySelector('.p2-dialog-info').textContent,'dg019.ra · disponível …','lendo, sem o nome');
 await tick();assert.equal(dialog.querySelector('.p2-dialog-info').textContent,'dg019.ra · disponível 95','sem a rota: o do painel');
 assert.deepEqual([...dialog.querySelectorAll('label')].map(l=>l.firstChild.textContent),['Quantidade','Observação']);
 assert.equal(field(dialog,'observacao').placeholder,'ex.: perda, avaria, uso interno');assert.equal(field(dialog,'observacao').maxLength,500);
 assert.deepEqual([...dialog.querySelectorAll('.form-footer button')].map(b=>b.textContent),['Cancelar','Lançar saída']);
 assert.doesNotMatch(dialog.textContent,/Bling/);
 assert.deepEqual(calls.filter(c=>c.path.startsWith('/api/estoque/')&&c.method!=='GET'),[],'abrir não grava');
 const form=dialog.querySelector('form');
 for(const bad of ['0','-2','1.5','']){field(form,'quantidade').value=bad;submit(form);await tick();assert.equal(posts().length,0,bad);assert.equal(form.querySelector('.p2-dialog-error').textContent,'Informe uma quantidade inteira maior que zero.');}
 // Acima do disponível (95): a tela não barra; quem recusa é o servidor, e a janela mostra.
 replies.push({status:422,body:{detail:{code:'sem_disponivel',message:'Só há 95 disponíveis.'}}});
 field(form,'quantidade').value='200';field(form,'observacao').value='avaria';submit(form);await tick(8);
 assert.equal(posts().length,1);assert.deepEqual(posts()[0].body,{sku:'dg019.ra',quantidade:200,observacao:'avaria'});
 assert.equal(form.querySelector('.p2-dialog-error').textContent,'Só há 95 disponíveis.');assert.ok(d.getElementById('p2-saida-dialog'));
 assert.deepEqual([...form.querySelectorAll('.form-footer button')].map(b=>[b.disabled,b.textContent]),[[false,'Cancelar'],[false,'Lançar saída']],'os botões voltam');
 // Outras recusas: a mensagem do servidor; quem não é administrador: 403.
 replies.push({status:422,body:{detail:{code:'inativo',message:'dg019.ra não pode ter saída de estoque.'}}});
 field(form,'quantidade').value='2';submit(form);await tick(8);
 assert.equal(form.querySelector('.p2-dialog-error').textContent,'dg019.ra não pode ter saída de estoque.');
 replies.push({status:403,body:{detail:{code:'admin_only'}}});
 submit(form);await tick(8);
 assert.equal(form.querySelector('.p2-dialog-error').textContent,'Só administrador pode fazer isso.');
 assert.notEqual(posts()[1].headers['Idempotency-Key'],posts()[0].headers['Idempotency-Key'],'recusa definitiva: chave nova');
 // Agora vai (sem observação = null): POST com cookie, JSON e a chave; a janela fecha e a lista é relida.
 const states=calls.filter(c=>c.path==='/api/erp-local/state').length,history=calls.filter(c=>c.path==='/api/erp-local/stock-movements').length;
 field(form,'observacao').value='  ';submit(form);await tick(8);
 const sent=posts().at(-1);
 assert.deepEqual([sent.method,sent.credentials,sent.headers['Content-Type'],sent.headers.Accept],['POST','same-origin','application/json','application/json']);
 assert.deepEqual(sent.body,{sku:'dg019.ra',quantidade:2,observacao:null});assert.match(sent.headers['Idempotency-Key'],/^[0-9a-f-]{36}$/);
 assert.equal(d.getElementById('p2-saida-dialog'),null);
 const notice=d.getElementById('notice');
 // M-300: "Saída lançada." sem reler o /state; os lançamentos do painel, sim (a conferência do lançamento).
 assert.equal(notice.textContent,'Saída lançada.');assert.equal(notice.classList.contains('error'),false);
 assert.equal(calls.filter(c=>c.path==='/api/erp-local/state').length,states,'não relê o state');
 assert.equal(calls.filter(c=>c.path==='/api/erp-local/stock-movements').length,history+1,'relê os lançamentos do painel');
 // Cancelar fecha sem enviar.
 const before=posts().length;d.querySelector('.p2-side [data-stock-saida]').click();d.querySelector('#p2-saida-form [data-dialog-close]').click();
 assert.equal(d.getElementById('p2-saida-dialog'),null);assert.equal(posts().length,before);
});

test('M-254: Saída — two clicks send once; without answer the window says so and the same send keeps the key; pendente, falhou and sem_confirmacao show the server text (the last two as error) and nothing is sent again',async()=>{
 const gate=deferred(),replies=[];
 const ctx=await p2Page({routes:{
  '/api/erp-local/stock-movements':{body:p2Moves},
  '/api/estoque/saidas':async body=>{const r=replies.shift();return typeof r==='function'?await r(body):r||{body:{id:'s1',sku:body.sku,quantidade:body.quantidade,estado:'ok',texto:''}};},
 }});
 const {dom,document:d,calls,submit}=ctx,posts=()=>calls.filter(c=>c.path==='/api/estoque/saidas'),key=i=>posts()[i].headers['Idempotency-Key'],notice=d.getElementById('notice');
 const send=async(q,obs='')=>{if(!d.getElementById('p2-saida-dialog'))d.querySelector('.p2-side [data-stock-saida]').click();const form=d.querySelector('#p2-saida-form');field(form,'quantidade').value=q;field(form,'observacao').value=obs;submit(form);await tick(8);return form;};
 const noAnswer='Não deu para confirmar. Tente de novo sem mudar nada: a saída não é lançada duas vezes.';
 d.querySelector('[data-stock-side="dg019.ra"]').click();await tick();
 // Dois cliques no Lançar saída = um envio; enquanto envia, os botões desligados e "Lançando…".
 replies.push(async body=>{await gate.promise;return {body:{id:'s1',sku:body.sku,quantidade:body.quantidade,estado:'ok',texto:''}};});
 d.querySelector('.p2-side [data-stock-saida]').click();
 let form=d.querySelector('#p2-saida-form');field(form,'quantidade').value='2';
 const go=form.querySelector('.form-footer button:not([type=button])');go.click();go.click();await tick(6);
 assert.deepEqual([...form.querySelectorAll('.form-footer button')].map(b=>[b.disabled,b.textContent]),[[true,'Cancelar'],[true,'Lançando…']]);
 assert.equal(posts().length,1,'um envio só');
 gate.resolve();await tick(10);
 assert.equal(posts().length,1);assert.equal(d.getElementById('p2-saida-dialog'),null);
 assert.equal(notice.textContent,'Saída lançada.');
 // Sem resposta: a frase na janela; a repetição do MESMO envio leva a MESMA chave.
 replies.push(new Error('rede'));form=await send('3','avaria');
 assert.equal(form.querySelector('.p2-dialog-error').textContent,noAnswer);assert.ok(d.getElementById('p2-saida-dialog'),'a janela fica');
 assert.equal(Object.keys(pendingKeys(dom)).length,1,'a chave fica guardada');
 replies.push({status:502,body:null});form=await send('3','avaria');
 assert.equal(key(2),key(1),'mesmo envio, mesma chave');assert.equal(form.querySelector('.p2-dialog-error').textContent,noAnswer,'5xx sem texto: a mesma frase');
 replies.push({status:503,body:{detail:{code:'saldo_indisponivel',message:'Não consegui conferir o saldo agora. Tente de novo.'}}});form=await send('3','avaria');
 assert.equal(key(3),key(1));assert.equal(form.querySelector('.p2-dialog-error').textContent,'Não consegui conferir o saldo agora. Tente de novo.','o texto do servidor');
 // pendente: o texto do servidor, sem erro; a janela fecha e a chave é descartada.
 replies.push({body:{id:'s2',sku:'dg019.ra',quantidade:3,estado:'pendente',texto:'Saída registrada. O DaVinci termina sozinho e avisa se precisar de alguém.'}});
 await send('3','avaria');
 assert.equal(key(4),key(1),'a mesma saída');assert.equal(d.getElementById('p2-saida-dialog'),null);assert.deepEqual(pendingKeys(dom),{});
 assert.equal(notice.textContent,'Saída registrada. O DaVinci termina sozinho e avisa se precisar de alguém.');assert.equal(notice.classList.contains('error'),false);
 // falhou e sem_confirmacao: o texto do servidor como erro; nada é reenviado.
 replies.push({body:{id:'s3',sku:'dg019.ra',quantidade:5,estado:'falhou',texto:'Só há 1 disponível.'}});
 await send('5');
 assert.notEqual(key(5),key(4),'envio novo, chave nova');
 assert.equal(notice.textContent,'Só há 1 disponível.');assert.ok(notice.classList.contains('error'));assert.equal(d.getElementById('p2-saida-dialog'),null);
 replies.push({body:{id:'s4',sku:'dg019.ra',quantidade:6,estado:'sem_confirmacao',texto:'Não deu para confirmar a saída. Confira o estoque antes de lançar de novo.'}});
 await send('6');
 assert.equal(notice.textContent,'Não deu para confirmar a saída. Confira o estoque antes de lançar de novo.');assert.ok(notice.classList.contains('error'));
 const count=posts().length;await tick(20);await dom.window.eval('refresh()');await tick(8);
 assert.equal(posts().length,count,'nada é reenviado sozinho');assert.deepEqual(pendingKeys(dom),{});
 // Sem texto na resposta: as frases do pedido.
 replies.push({body:{id:'s5',sku:'dg019.ra',quantidade:1,estado:'falhou',texto:''}});await send('1');
 assert.equal(notice.textContent,'A saída não foi lançada.');assert.ok(notice.classList.contains('error'));
 // A janela some durante o envio sem resposta: na faixa, sem pedir para repetir.
 const late=deferred();replies.push(async()=>{await late.promise;return new Error('rede');});
 d.querySelector('.p2-side [data-stock-saida]').click();const dialog=d.getElementById('p2-saida-dialog');form=dialog.querySelector('form');
 field(form,'quantidade').value='1';submit(form);await tick(4);
 dialog.dispatchEvent(new dom.window.Event('close'));assert.equal(d.getElementById('p2-saida-dialog'),null);
 late.resolve();await tick(10);
 assert.equal(notice.textContent,'Pode ter sido gravado (a janela foi fechada durante o envio): confira os lançamentos antes de lançar de novo.');
});

test('M-254: manual entries become lines — "quem · observacao" as text in Entrada or Saída by the tipo, at lancada_em; z2825 = 11, 2, 9, 0, 9; 12 = 10 manual + a sale of 2',async()=>{
 const base={reserved_delta:'0',reason:'Espelho do Bling',kind:'bling.mirror',depot:'geral',unit_cost:null,orders:[],transferencias:[]};
 const moves={
  z2825:[
   {...base,created_at:'2026-12-02T15:12:00Z',physical_delta:'-2',manuais:[{tipo:'saida',numero:'S1',quantidade:'2',observacao:'avaria',quem:'harry potter',lancada_em:'2026-12-02T15:10:00+00:00'}]},
   {...base,created_at:'2026-12-02T15:05:00Z',physical_delta:'10',manuais:[{tipo:'entrada',numero:'E3',quantidade:'10',observacao:'compra',quem:'harry potter',lancada_em:'2026-12-02T15:02:00+00:00'}]},
   {...base,created_at:'2026-11-05T12:00:00Z',physical_delta:'1',reason:'saldo e reserva de abertura',kind:'catalog.bootstrap',unit_cost:'5',manuais:[]},
  ],
  'dg019.ra':[
   {...base,created_at:'2026-12-02T14:12:00Z',physical_delta:'-12',orders:[{number:'310500',quantity:'2',shipped_at:'2026-12-02T14:05:00+00:00'}],manuais:[{tipo:'saida',numero:'S7',quantidade:'10',observacao:'<b>perda</b> "na bancada"',quem:'harry potter',lancada_em:'2026-12-02T14:09:00+00:00'}]},
   {...base,created_at:'2026-12-01T13:00:00Z',physical_delta:'3',manuais:[{tipo:'entrada',numero:'E4',quantidade:'3',observacao:null,quem:'harry potter',lancada_em:'2026-12-01T12:58:00+00:00'}]},
   {...base,created_at:'2026-11-30T13:00:00Z',physical_delta:'-1',manuais:[]},
  ],
 };
 const p=m233Row('z2825',9,9,{name:'Uranyx A17 Pro Max 12.128',position:20});
 const {document:d}=await p2Page({products:[...p2Rows,p],routes:{'/api/erp-local/stock-movements':(_,c)=>{const sku=new URL(c.url,'http://x').searchParams.get('sku');return {body:{...p2Moves,items:moves[sku]||[],...(sku==='z2825'?{entries:'11',exits:'2',bling:{reserved:'0',available:'9'}}:{}),sku}};}}});
 const rows=()=>[...d.querySelectorAll('.p2-side table.p2-moves tbody tr')];
 d.querySelector('[data-stock-side="z2825"]').click();await tick();
 // O exemplo do pedido (foto): Entrada 10 e Saída 2 por harry potter = 11, 2, 9, 0, 9.
 assert.deepEqual([...d.querySelectorAll('.p2-side .p2-fact+.p2-fact strong')].map(e=>e.textContent),['11','2','9','0','9']);
 assert.deepEqual(rows().map(cellsOf),[
  ['02/12/2026 12:10','—','2','harry potter · avaria'],
  ['02/12/2026 12:02','10','—','harry potter · compra'],
  ['05/11/2026 09:00','1','—','saldo e reserva de abertura'],
 ]);
 assert.deepEqual(rows().map(r=>r.querySelector('td.p2-obs').title),['harry potter · avaria','harry potter · compra','saldo e reserva de abertura'],'o texto inteiro na dica');
 d.querySelector('[data-stock-side="dg019.ra"]').click();await tick();
 // -12 = 10 da saída manual + a venda de 2; a entrada sem observação: só quem lançou; o resto como antes.
 assert.deepEqual(rows().map(cellsOf),[
  ['02/12/2026 11:09','—','10','harry potter · <b>perda</b> "na bancada"'],
  ['02/12/2026 11:05','—','2','V310500'],
  ['01/12/2026 09:58','3','—','harry potter'],
  ['30/11/2026 10:00','—','1','Ajuste automático'],
 ]);
 const obs=rows().map(r=>r.querySelector('td.p2-obs'));
 assert.equal(obs[0].children.length,0,'só texto');assert.equal(obs[0].querySelector('b,button,[data-open-order]'),null);
 assert.equal(obs[0].innerHTML,'harry potter · &lt;b&gt;perda&lt;/b&gt; "na bancada"');
 assert.equal(obs[0].title,'harry potter · <b>perda</b> "na bancada"');
 assert.equal(obs[1].querySelector('[data-open-order]').dataset.openOrder,'310500');assert.equal(obs[1].title,'','a venda tem a dica no botão');
 assert.doesNotMatch(d.querySelector('.p2-side').textContent,/S7|E4|Bling/,'sem o número do lançamento');
});

test('M-254: stockLines puts transfers, manual entries, sales and the rest of the same entry, never more than it; the tipo picks the column; without manuais, as before',async()=>{
 const {dom}=await setup({}),lines=items=>JSON.parse(JSON.stringify(dom.window.eval('stockLines')(items).map(l=>[l.physical_delta,l.order,l.transfer,l.manual??null,l.created_at])));
 const base={reserved_delta:'0',reason:'Espelho do Bling',created_at:'2026-12-02T14:12:00Z'};
 const t=(q)=>({numero:'T1',quantidade:q,observacao:'cd --> sp',lancada_em:'2026-12-02T14:12:00Z'});
 const s=(q,extra={})=>({tipo:'saida',numero:'S1',quantidade:q,observacao:'avaria',quem:'harry potter',lancada_em:'2026-12-02T14:12:00Z',...extra});
 // Na mesma hora: transferência, manual, venda e o resto, somando o lançamento.
 assert.deepEqual(lines([{...base,physical_delta:'-15',transferencias:[t('5')],manuais:[s('4')],orders:[{number:'310500',quantity:'3',shipped_at:'2026-12-02T14:12:00Z'}]}]),[
  ['-5','','cd --> sp',null,'2026-12-02T14:12:00Z'],['-4','','','harry potter · avaria','2026-12-02T14:12:00Z'],['-3','310500','',null,'2026-12-02T14:12:00Z'],['-3','','',null,'2026-12-02T14:12:00Z']]);
 // O manual maior que o que sobra leva só o resto; o do outro sentido não entra; sem hora, a do lançamento.
 assert.deepEqual(lines([{...base,physical_delta:'-6',transferencias:[t('4')],manuais:[{...s('9'),lancada_em:null},{...s('1'),tipo:'entrada'}],orders:[{number:'1',quantity:'1'}]}]),[
  ['-4','','cd --> sp',null,'2026-12-02T14:12:00Z'],['-2','','','harry potter · avaria','2026-12-02T14:12:00Z']]);
 // Entrada: só quem lançou, ou só a observação (o que houver).
 assert.deepEqual(lines([{...base,physical_delta:'5',manuais:[{tipo:'entrada',numero:'E1',quantidade:'3',observacao:'',quem:'harry potter',lancada_em:'2026-12-02T14:10:00Z'},{tipo:'entrada',numero:'E2',quantidade:'1',observacao:'compra',quem:null,lancada_em:'2026-12-02T14:11:00Z'}]}]),[
  ['1','','',null,'2026-12-02T14:12:00Z'],['1','','','compra','2026-12-02T14:11:00Z'],['3','','','harry potter','2026-12-02T14:10:00Z']]);
 // Sem a chave manuais (resposta de antes): igual a antes.
 assert.deepEqual(lines([{...base,physical_delta:'-3',orders:[{number:'1',quantity:'1',shipped_at:'2026-12-02T14:10:00Z'}]}]),[
  ['-2','','',null,'2026-12-02T14:12:00Z'],['-1','1','',null,'2026-12-02T14:10:00Z']]);
});

test('M-254: inside the DaVinci (html[data-tema]) the panel follows the Prévia 68 tables — no vertical line, centred, header colour 11px/700, Data 116px, Entrada and Saída 52px; without the theme, as before; the open row light blue in every theme',async()=>{
 const {dom,document:d}=await p2Page({routes:{'/api/erp-local/stock-movements':m254Moves}});
 withRealCss(d);
 const css=el=>dom.window.getComputedStyle(el),side=()=>d.querySelector('.p2-side'),moves=()=>side().querySelector('table.p2-moves');
 d.querySelector('[data-stock-side="dg019.ra"]').click();await tick();
 const linhas=()=>[...moves().querySelectorAll('thead th.p2-num, tbody td.p2-num'),...side().querySelectorAll('td.p2-fact+td.p2-fact')].map(el=>css(el).borderLeftWidth);
 const centro=()=>[...side().querySelectorAll('.p2-fact-box'),...moves().querySelectorAll('thead th, tbody td')].map(el=>css(el).textAlign);
 const cabecalho=()=>[...moves().querySelectorAll('thead th')].map(th=>[css(th).backgroundColor,css(th).color,css(th).fontSize,css(th).fontWeight]);
 const larguras=()=>[...moves().querySelectorAll('col')].map(c=>css(c).width);
 const aberta=()=>css(d.querySelector('.p2-list tbody tr.is-open > td:nth-child(2)')).backgroundColor;
 // Sem tema (o ERP aberto sozinho): como hoje — com o traço, à esquerda, cabeçalho branco 11px/600, 120 e 72px.
 assert.equal(d.documentElement.getAttribute('data-tema'),null);
 assert.ok(linhas().every(w=>w==='1px'));
 assert.deepEqual([...new Set(centro().slice(0,5))],['left']);
 assert.deepEqual(cabecalho()[0],['rgb(255, 255, 255)','rgb(15, 23, 41)','11px','600']);
 assert.deepEqual(larguras(),['120px','72px','72px','auto']);
 assert.equal(aberta(),'rgb(239, 246, 255)','a linha aberta já é azul-clara');
 for(const tema of ['azul','rosa','amarelo']){
  d.documentElement.setAttribute('data-tema',tema);
  assert.ok(linhas().every(w=>w==='0px'),`${tema}: sem linha vertical`);
  assert.deepEqual([...new Set(centro())],['center'],`${tema}: números, cabeçalho e lançamentos no centro`);
  assert.deepEqual([...new Set(cabecalho().map(String))],[['var(--tema-cabecalho,rgb(229,231,235))','var(--tema-cabecalho-texto,rgb(15,23,41))','11px','700'].join(',')]);
  assert.deepEqual(larguras(),['116px','52px','52px','auto']);
  assert.deepEqual([...new Set([...moves().querySelectorAll('tbody td')].map(td=>css(td).fontSize))],['12px']);
  assert.equal(css(moves().querySelector('tbody td.p2-obs')).whiteSpace,'nowrap');assert.equal(css(moves().querySelector('tbody td.p2-obs')).textOverflow,'ellipsis');
  assert.equal(aberta(),'rgb(239, 246, 255)',`${tema}: a linha aberta azul-clara em todo tema`);
 }
 // As peças do kit também no centro e sem o traço; o "Por kit" fica com 72px.
 d.querySelector('[data-stock-side="dg019.ra+a001.ra"]').click();await tick();
 const parts=side().querySelector('table.p2-parts');
 assert.deepEqual([...new Set([...parts.querySelectorAll('th,td')].map(el=>css(el).textAlign))],['center']);
 assert.deepEqual([...new Set([...parts.querySelectorAll('.p2-num')].map(el=>css(el).borderLeftWidth))],['0px']);
 assert.deepEqual([...parts.querySelectorAll('col')].map(c=>css(c).width),['auto','72px','130px']);
 // Fora do DaVinci de novo: o traço volta (as regras do CSS estão em test_produtos2_visual.py).
 d.documentElement.removeAttribute('data-tema');
 assert.deepEqual([...new Set([...parts.querySelectorAll('.p2-num')].map(el=>css(el).borderLeftWidth))],['1px']);
});

// M-255 (02/12/2026): "Tabela de estoque" no fim do Layout da aba Produtos. Ligada, o quadro da direita fica
// sempre (como antes); desligada (o começo de todos), ele abre no número do Estoque e some no 2º clique.
const m255Key='erp.produtos2.tabela_estoque';
const m255Side=d=>d.querySelector('.p2-split > .p2-side');
const m255OpenCells=d=>[...d.querySelectorAll('.p2-stock-cell.is-open [data-stock-side]')].map(b=>b.dataset.stockSide);
// A caixinha "Tabela de estoque" (abre o Layout se estiver fechado).
const m255Box=d=>{if(!d.querySelector('[data-bar-menu-box=layout]'))d.querySelector('[data-bar-menu=layout]').click();return d.querySelector('[data-bar-menu-box=layout] [data-layout-tabela-estoque]');};
const m255Facts=d=>[...m255Side(d).querySelectorAll('.p2-fact+.p2-fact strong')].map(e=>e.textContent);
// O exemplo do pedido: z2825 com 1 e z2826 com 0.
const m255Rows=()=>[...JSON.parse(JSON.stringify(p2Rows)),
 {sku:'z2825',name:'Mala avulsa 2825',kind:'simple',position:21,components:[],price:'1',balances:[{depot:'geral',physical:'1',reserved:'0',available:'1'}],details:{version:0,status:'active'},category:{id:'c3'}},
 {sku:'z2826',name:'Mala avulsa 2826',kind:'simple',position:20,components:[],price:'1',balances:[{depot:'geral',physical:'0',reserved:'0',available:'0'}],details:{version:0,status:'active'},category:{id:'c3'}}];
const m255Moves=(_,c)=>{const sku=new URL(c.url,'http://x').searchParams.get('sku');
 if(sku==='z2825')return {body:{items:[{created_at:'2026-12-02T12:00:00Z',physical_delta:'1',reserved_delta:'0',reason:'entrada de mercadoria',kind:'stock.post',depot:'geral',unit_cost:null}],total:1,entries:'1',exits:'0',bling:{reserved:'0',available:'1'},sku,depot:''}};
 if(sku==='z2826')return {body:{items:[],total:0,entries:'0',exits:'0',bling:{reserved:'0',available:'0'},sku,depot:''}};
 return {body:{...p2Moves,sku}};};

test('M-255: Tabela de estoque at the end of the Layout — after the six columns of M-229, a thin line and the same box without Filtrar, its own attribute; Marcar todas and Limpar do not touch it, it does not light the Layout, and the columns, erp.produtos2.colunas and the Excel stay the same',async()=>{
 const e=await excelPage(await listPage()),d=e.document,w=e.dom.window;
 const before=(await e.download()).rows;
 const menu=e.layout(),box=m255Box(d);
 // No fim do menu, depois da lista das colunas (a última é a Garantia, da M-229).
 assert.equal(menu.lastElementChild.className,'p2-layout-extra');
 assert.equal(menu.lastElementChild.previousElementSibling.className,'p2-layout-options');
 assert.equal([...menu.querySelectorAll('[data-layout-row]')].at(-1).dataset.layoutRow,'garantia');
 assert.deepEqual([...menu.querySelectorAll('[data-layout-column]')].map(i=>i.dataset.layoutColumn),layoutRowsOrder,'as colunas não mudam');
 // Igual às outras: uma linha com a caixa de marcar dentro do rótulo; sem "Filtrar" e sem data-layout-column.
 assert.equal(box.closest('label').textContent,'Tabela de estoque');assert.equal(box.type,'checkbox');
 assert.ok(box.closest('label').parentElement.classList.contains('p2-layout-row'));
 assert.equal(box.closest('.p2-layout-extra').querySelector('[data-layout-filter],[data-layout-column],[data-layout-row]'),null);
 assert.equal(box.checked,false,'sem escolha: desligada');
 // "Marcar todas" e "Limpar" só mexem nas colunas.
 menu.querySelector('[data-layout-all]').click();assert.equal(m255Box(d).checked,false);
 d.querySelector('[data-layout-none]').click();assert.equal(m255Box(d).checked,false);
 assert.equal(w.localStorage.getItem(m255Key),null,'nada guardado na chave dela');
 e.change(m255Box(d),true);
 assert.ok(d.querySelector('[data-bar-menu-box=layout]'),'vale na hora, com o menu aberto');
 assert.equal(m255Box(d).checked,true);assert.equal(d.activeElement,m255Box(d),'o foco continua na caixinha');
 assert.equal(w.localStorage.getItem(m255Key),'1');
 d.querySelector('[data-layout-all]').click();assert.equal(m255Box(d).checked,true,'Marcar todas não desliga');
 const colunas=w.localStorage.getItem('erp.produtos2.colunas');
 assert.deepEqual(Object.keys(JSON.parse(colunas)),layoutRowsOrder,'fora de erp.produtos2.colunas');
 e.change(m255Box(d),false);assert.equal(w.localStorage.getItem(m255Key),'0');e.change(m255Box(d),true);
 assert.equal(w.localStorage.getItem('erp.produtos2.colunas'),colunas,'ligar e desligar não grava as colunas');
 assert.ok(!d.querySelector('[data-bar-menu=layout]').classList.contains('is-filtered'),'não acende o Layout');
 assert.ok(!e.heads().includes('Tabela de estoque'));
 const after=(await e.download()).rows;
 assert.deepEqual(after,before,'o Excel não muda');
 // As outras abas (e o Layout delas) não têm a caixinha nem o quadro.
 for(const view of ['listings','product_ads']){
  d.querySelector(`[data-products-view=${view}]`).click();await tick();
  d.querySelector('[data-lst-menu=layout]')?.click();
  assert.equal(d.querySelector('[data-layout-tabela-estoque],.p2-layout-extra,.p2-side'),null,view);
 }
});

test('M-255: the choice — none, "0" or anything else is off (no panel, the list uses the whole width), "1" is on with the empty panel; a browser that does not keep it works until reload, without error',async()=>{
 const split=d=>[...d.querySelector('.p2-split').children].map(c=>c.className);
 for(const saved of [null,'0','x','true',' 1']){
  const {document:d}=await p2Page({beforeOpen:saved===null?undefined:win=>win.localStorage.setItem(m255Key,saved)});
  assert.deepEqual(split(d),['p2-split-list'],`${saved}: sem o quadro nem o espaço dele`);
  assert.equal(m255Box(d).checked,false,String(saved));
 }
 const on=await p2Page({beforeOpen:tabelaEstoqueLigada});
 assert.deepEqual(split(on.document),['p2-split-list','p2-side']);
 assert.equal(m255Side(on.document).textContent.trim(),'Clique no estoque de um produto para ver os lançamentos');
 assert.equal(m255Box(on.document).checked,true);
 // Navegador que não guarda (o acesso ao localStorage dá erro): desligada; ligar vale até recarregar.
 const blocked=win=>Object.defineProperty(win,'localStorage',{configurable:true,get(){throw new win.DOMException('bloqueado','SecurityError');}});
 const b=await p2Page({beforeOpen:blocked}),bd=b.document;
 assert.equal(m255Side(bd),null);
 b.change(m255Box(bd),true);
 assert.equal(m255Side(bd).textContent.trim(),'Clique no estoque de um produto para ver os lançamentos');
 assert.equal(bd.getElementById('notice').hidden,true,'sem erro');
 bd.querySelector('[data-stock-side="dg019.ra"]').click();await tick();
 bd.querySelector('[data-stock-side="dg019.ra"]').click();await tick();
 assert.ok(m255Side(bd).querySelector('.p2-fact'),'ligada: o 2º clique não fecha');
 const reloaded=await p2Page({beforeOpen:blocked});
 assert.equal(m255Side(reloaded.document),null,'recarregou: desligada de novo');
});

test('M-255: off — the request example: the list in the whole screen; the 1 of z2825 opens (light-blue row and outline), the 0 of z2826 switches, the 0 of z2826 again closes everything; nothing else moves',async()=>{
 const {dom,document:d,calls,pick}=await p2Page({products:m255Rows(),routes:{'/api/erp-local/stock-movements':m255Moves}});
 const w=dom.window,moves=()=>calls.filter(c=>c.path==='/api/erp-local/stock-movements').map(c=>new URL(c.url,'http://x').searchParams.get('sku'));
 Object.defineProperty(w.HTMLElement.prototype,'scrollLeft',{configurable:true,get(){return this._esquerda||0;},set(v){this._esquerda=v;}});
 const jumps=[];w.scrollTo=(...a)=>jumps.push(a);
 assert.equal(m255Side(d),null,'desligada: sem quadro');assert.deepEqual(m254OpenRows(d),[]);
 // A página, a busca, os filtros, as caixas marcadas e a rolagem da lista não mudam ao abrir e fechar.
 searchFor(dom,d,'z282');await tick();pick('z2826');
 const frame=()=>d.querySelector('.product-list .p2-list-frame'),pager=()=>d.querySelector('.p2-pager span').textContent;
 const keep=()=>[listed(d),pager(),d.querySelector('#catalog-search [name=query]').value,barCount(d),d.querySelector('[data-product-select="z2826"]').checked,frame().scrollLeft];
 frame().scrollLeft=140;const kept=keep();
 assert.deepEqual(kept,[['z2825','z2826'],'1–2 de 2','z282','2 produtos · 1 selecionado',true,140]);
 d.querySelector('[data-stock-side="z2825"]').click();await tick();
 assert.equal(d.querySelector('[data-stock-side="z2825"]').textContent,'1');
 assert.deepEqual(m255Facts(d),['1','0','1','0','1'],'Entradas 1, Saídas 0, Saldo atual 1, Reservado 0, Disponível 1');
 assert.deepEqual(m254OpenRows(d),['z2825'],'a linha azul-clara');assert.deepEqual(m255OpenCells(d),['z2825'],'o contorno na célula');
 assert.deepEqual(keep(),kept);
 d.querySelector('[data-stock-side="z2826"]').click();await tick();
 assert.deepEqual(m255Facts(d),['0','0','0','0','0'],'troca');assert.deepEqual(m254OpenRows(d),['z2826']);
 assert.deepEqual(keep(),kept);
 d.querySelector('[data-stock-side="z2826"]').click();await tick();
 assert.equal(m255Side(d),null,'de novo no mesmo: some');
 assert.deepEqual([...d.querySelector('.p2-split').children].map(c=>c.className),['p2-split-list']);
 assert.deepEqual(m254OpenRows(d),[]);assert.deepEqual(m255OpenCells(d),[]);
 assert.deepEqual(keep(),kept);assert.deepEqual(jumps,[],'a página não pula');
 assert.deepEqual(moves(),['z2825','z2826'],'fechar não lê nada');
 // Abre de novo no mesmo número.
 d.querySelector('[data-stock-side="z2826"]').click();await tick();
 assert.deepEqual(m254OpenRows(d),['z2826']);assert.deepEqual(m255Facts(d),['0','0','0','0','0']);
 // Ligada: quadro vazio ao abrir.
 const on=await p2Page({products:m255Rows(),beforeOpen:tabelaEstoqueLigada});
 assert.equal(m255Side(on.document).textContent.trim(),'Clique no estoque de um produto para ver os lançamentos');
});

test('M-255: on — the second click on the same number does not close; turning on keeps the open product, turning off closes at once',async()=>{
 const c=await p2Page({beforeOpen:tabelaEstoqueLigada,routes:{'/api/erp-local/stock-movements':m255Moves}}),d=c.document,w=c.dom.window;
 d.querySelector('[data-stock-side="dg019.ra"]').click();await tick();
 d.querySelector('[data-stock-side="dg019.ra"]').click();await tick();
 assert.deepEqual(m255Facts(d),['220','122','98','3','95'],'ligada: continua');assert.deepEqual(m254OpenRows(d),['dg019.ra']);
 d.querySelector('[data-stock-side="dg019.sp"]').click();await tick();
 assert.deepEqual(m254OpenRows(d),['dg019.sp'],'outro número troca');
 // Desligar com produto aberto fecha na hora (o menu continua aberto).
 c.change(m255Box(d),false);
 assert.equal(m255Side(d),null);assert.deepEqual(m254OpenRows(d),[]);assert.deepEqual(m255OpenCells(d),[]);
 assert.ok(d.querySelector('[data-bar-menu-box=layout]'));assert.equal(w.localStorage.getItem(m255Key),'0');
 // Ligar sem produto: o quadro vazio.
 c.change(m255Box(d),true);
 assert.equal(m255Side(d).textContent.trim(),'Clique no estoque de um produto para ver os lançamentos');
 // Desligada, abre; ligar mantém o produto aberto.
 c.change(m255Box(d),false);d.body.click();
 d.querySelector('[data-stock-side="dg019.ra"]').click();await tick();
 c.change(m255Box(d),true);
 assert.deepEqual(m255Facts(d),['220','122','98','3','95']);assert.deepEqual(m254OpenRows(d),['dg019.ra']);
 d.body.click();d.querySelector('[data-stock-side="dg019.ra"]').click();await tick();
 assert.deepEqual(m254OpenRows(d),['dg019.ra'],'e o 2º clique não fecha');
});

test('M-255: off — closes when there is nowhere left to click: a page, search or filter that takes the row away, or the Estoque column off (also Limpar); one that keeps it does not close',async()=>{
 const c=await p2Page({routes:{'/api/erp-local/stock-movements':m255Moves}}),{dom,document:d}=c;
 const open=sku=>{d.querySelector(`.p2-list [data-stock-side="${sku}"]`).click();};
 open('dg019.ra');await tick();
 searchFor(dom,d,'dg019');await tick();
 assert.deepEqual(m254OpenRows(d),['dg019.ra'],'a busca que mantém a linha não fecha');
 searchFor(dom,d,'dg019.sp');await tick();
 assert.equal(m255Side(d),null,'a busca que tira a linha fecha');
 searchFor(dom,d,'');await tick();
 assert.equal(m255Side(d),null,'e não volta sozinho');assert.deepEqual(m254OpenRows(d),[]);
 // Busca enquanto digita (a barra de cima da lista).
 open('dg019.ra');await tick();
 const query=d.querySelector('#catalog-search [name=query]');query.value='zzz';query.dispatchEvent(new dom.window.Event('input',{bubbles:true}));
 await new Promise(r=>setTimeout(r,300));
 assert.equal(m255Side(d),null);
 const again=d.querySelector('#catalog-search [name=query]');again.value='';again.dispatchEvent(new dom.window.Event('input',{bubbles:true}));await new Promise(r=>setTimeout(r,300));
 assert.equal(listed(d).length,9);
 // Filtro da barra que mantém e que tira a linha (Situação: desmarcar Inativo mantém; Ativo tira).
 open('dg019.ra');await tick();
 const situation=label=>[...openMenu(d,'situation').querySelectorAll('label')].find(l=>l.textContent.trim()===label).querySelector('input');
 c.change(situation('Inativo'),false);await tick();
 assert.deepEqual(listed(d).includes('dg019.ci'),false);assert.deepEqual(m254OpenRows(d),['dg019.ra'],'filtro que mantém');
 c.change(situation('Ativo'),false);await tick();
 assert.equal(m255Side(d),null,'filtro que tira');
 allOf(d,'situation');await tick();d.body.click();
 // Filtro do Layout (Categoria): sem a Mala mantém; sem o Celular tira.
 open('dg019.ra');await tick();
 m255Box(d);d.querySelector('[data-bar-menu-box=layout] [data-layout-filter=category]').click();
 const valor=v=>[...d.querySelectorAll('[data-layout-value=category]')].find(i=>i.value===v);
 c.change(valor('Celular Kit'),false);
 assert.deepEqual(m254OpenRows(d),['dg019.ra'],'filtro do Layout que mantém');
 c.change(valor('Celular'),false);
 assert.equal(m255Side(d),null,'filtro do Layout que tira');
 d.querySelector('[data-layout-filter-all=category]').click();d.body.click();
 // A coluna Estoque desmarcada fecha; marcar de novo não reabre.
 open('dg019.sp');await tick();
 c.change(m255Box(d).closest('[data-bar-menu-box]').querySelector('[data-layout-column=stock]'),false);
 assert.equal(m255Side(d),null);assert.deepEqual(m254OpenRows(d),[]);
 c.change(d.querySelector('[data-layout-column=stock]'),true);
 assert.equal(m255Side(d),null);
 // "Marcar todas" não fecha; "Limpar" tira a coluna Estoque e fecha.
 d.body.click();open('dg019.sp');await tick();
 m255Box(d);d.querySelector('[data-layout-all]').click();
 assert.deepEqual(m254OpenRows(d),['dg019.sp']);
 d.querySelector('[data-layout-none]').click();
 assert.equal(m255Side(d),null);
 d.querySelector('[data-layout-all]').click();assert.equal(m255Side(d),null);
 // Página: outra página tira a linha e fecha; voltar não reabre.
 const rows=Array.from({length:101},(_,i)=>({sku:`pg${String(i).padStart(3,'0')}`,name:`Produto ${i}`,kind:'simple',position:200-i,components:[],price:'1',balances:[{depot:'geral',physical:'1',reserved:'0',available:'1'}],details:{version:0,status:'active'},category:{id:'c1'}}));
 const p=await p2Page({products:rows,routes:{'/api/erp-local/stock-movements':m254Moves}}),pd=p.document,first=listed(pd)[0];
 pd.querySelector(`[data-stock-side="${first}"]`).click();await tick();
 assert.deepEqual(m254OpenRows(pd),[first]);
 pd.querySelector('.p2-pager [data-catalog-offset="100"]').click();await tick();
 assert.equal(m255Side(pd),null,'outra página: fecha');
 pd.querySelector('.p2-pager [data-catalog-offset="0"]').click();await tick();
 assert.equal(m255Side(pd),null);assert.deepEqual(m254OpenRows(pd),[]);
});

test('M-255: off — Atualizar, the reading of each minute and a launch do not close, even when the row leaves the page; a late answer of a closed panel is ignored without notice',async()=>{
 const rows=JSON.parse(JSON.stringify(p2Rows));
 let hold=null;
 const c=await p2Page({products:rows,routes:{
  '/api/erp-local/stock-movements':(body,call)=>hold?hold.then(v=>v||m254Moves(body,call)):m254Moves(body,call),
  '/api/estoque/entradas':body=>({body:{id:'e1',sku:body.sku,quantidade:body.quantidade,estado:'ok'}}),
 }}),{dom,document:d}=c;
 // Estoque: só Positivo; o dg019.sp (57) aberto.
 onlyThese(dom,d,'stock',['Positivo']);await tick();
 d.querySelector('[data-stock-side="dg019.sp"]').click();await tick();
 assert.deepEqual(m254OpenRows(d),['dg019.sp']);
 d.querySelector('#catalog-search [data-products-refresh]').click();await tick(8);
 assert.deepEqual(m254OpenRows(d),['dg019.sp'],'Atualizar não fecha');
 // Lançar uma entrada: a janela fecha, a lista é relida e o quadro continua.
 d.querySelector('.p2-side [data-stock-include]').click();
 const form=d.querySelector('#p2-include-form');field(form,'quantidade').value='2';c.submit(form);await tick(10);
 assert.equal(d.getElementById('notice').textContent,'Entrada lançada.');
 assert.deepEqual(m254OpenRows(d),['dg019.sp'],'lançar não fecha');
 // O saldo do dg019.sp zera: na releitura a linha sai da página (filtro Positivo), e o quadro continua
 // (com o código, M-254).
 rows.find(r=>r.sku==='dg019.sp').balances=[{depot:'geral',physical:'0',reserved:'0',available:'0'}];
 await dom.window.eval('refresh()');await tick(8);
 assert.ok(!listed(d).includes('dg019.sp'));
 assert.equal(m255Side(d).querySelector('.p2-side-code').textContent,'dg019.sp','a releitura não fecha');
 // Agora mudar o filtro: a linha não está na página, fecha.
 allOf(d,'stock');await tick();
 assert.deepEqual(m254OpenRows(d),['dg019.sp'],'tudo marcado: a linha voltou, continua');
 onlyThese(dom,d,'stock',['Positivo']);await tick();
 assert.equal(m255Side(d),null,'o filtro tira a linha: fecha');
 // Resposta atrasada de um quadro já fechado: ignorada, sem aviso (a que chega e a que falha).
 allOf(d,'stock');await tick();
 for(const outcome of ['chega','falha','recusa']){
  let release;hold=new Promise((ok,fail)=>{release=()=>outcome==='falha'?fail(new Error('rede')):ok(outcome==='recusa'?{status:500,body:{message:'Não foi possível ler os lançamentos.'}}:null);});
  d.getElementById('notice').hidden=true;
  d.querySelector('[data-stock-side="dg019.ra"]').click();await tick();
  d.querySelector('[data-stock-side="dg019.ra"]').click();await tick();
  assert.equal(m255Side(d),null);
  release();await tick(8);
  assert.equal(m255Side(d),null,outcome);assert.deepEqual(m254OpenRows(d),[]);
  assert.equal(d.getElementById('notice').hidden,true,`${outcome}: sem aviso`);
 }
 hold=null;
});

test('M-255: off — a kit piece: Abrir componente switches to the piece, the kit number brings back the kit, the piece number in the list closes; tabs, the cadastro and F5',async()=>{
 const c=await p2Page({routes:{'/api/erp-local/stock-movements':m254Moves}}),{dom,document:d}=c;
 const code=()=>m255Side(d)?.querySelector('.p2-side-code')?.textContent||'';
 d.querySelector('.p2-list [data-stock-side="dg019.ra+a001.ra"]').click();await tick();
 assert.match(m255Side(d).textContent,/A movimentação ocorre nas peças da composição/);
 m255Side(d).querySelector('[data-stock-side="a001.sp"]').click();await tick();
 assert.equal(code(),'a001.sp','a peça aberta pelo kit');assert.deepEqual(m254OpenRows(d),['a001.sp']);
 d.querySelector('.p2-list [data-stock-side="dg019.ra+a001.ra"]').click();await tick();
 assert.match(m255Side(d).textContent,/A movimentação ocorre nas peças da composição/,'o número do kit volta a ele');
 assert.deepEqual(m254OpenRows(d),['dg019.ra+a001.ra']);
 m255Side(d).querySelector('[data-stock-side="a001.sp"]').click();await tick();
 d.querySelector('.p2-list [data-stock-side="a001.sp"]').click();await tick();
 assert.equal(m255Side(d),null,'o número da peça na lista fecha tudo');
 // A peça fora da página (busca só com o kit) fica aberta até a lista mudar.
 searchFor(dom,d,'Kit F105');await tick();
 d.querySelector('.p2-list [data-stock-side="dg019.ra+a001.ra"]').click();await tick();
 m255Side(d).querySelector('[data-stock-side="a001.sp"]').click();await tick();
 assert.deepEqual(listed(d),['dg019.ra+a001.ra']);assert.equal(code(),'a001.sp');
 d.querySelector('.p2-list [data-stock-side="dg019.ra+a001.ra"]').click();await tick();
 assert.deepEqual(m254OpenRows(d),['dg019.ra+a001.ra']);
 searchFor(dom,d,'');await tick();
 // Trocar de aba e abrir um cadastro: na volta, como estava.
 d.querySelector('.p2-list [data-stock-side="dg019.ra"]').click();await tick();
 d.querySelector('[data-products-view=listings]').click();await tick();
 assert.equal(m255Side(d),null);
 d.querySelector('[data-products-view=products]').click();await tick();
 assert.deepEqual(m254OpenRows(d),['dg019.ra'],'voltou da aba Anúncios');assert.deepEqual(m255Facts(d),['220','122','98','3','95']);
 d.querySelector('[data-edit-product="dg019.sp"]').click();await tick(8);
 d.getElementById('product-edit-cancel').click();await tick(8);
 assert.deepEqual(m254OpenRows(d),['dg019.ra'],'voltou do cadastro');
 // F5: nenhum produto aberto e a opção como estava.
 c.change(m255Box(d),true);
 const saved=dom.window.localStorage.getItem(m255Key);
 const f5=await p2Page({beforeOpen:win=>win.localStorage.setItem(m255Key,saved)});
 assert.equal(m255Side(f5.document).textContent.trim(),'Clique no estoque de um produto para ver os lançamentos');
 assert.deepEqual(m254OpenRows(f5.document),[]);assert.equal(m255Box(f5.document).checked,true);
 c.change(m255Box(d),false);
 const f5b=await p2Page({beforeOpen:win=>win.localStorage.setItem(m255Key,dom.window.localStorage.getItem(m255Key))});
 assert.equal(m255Side(f5b.document),null);
});

// M-300 (02/12/2026): Estoque › aba Produtos — Saída, Entrada e Transferir aparecem na hora (a linha
// provisória), os números acompanham sozinhos (a rota leve do ERP, GET /api/erp-local/stock-changes, M-298)
// e a janela mostra o disponível de verdade (GET /api/estoque/disponivel, M-299). O ERP de mentira: o saldo
// de cada SKU, os lançamentos (/stock-movements, com manuais e transferencias), a marca da rota leve e o que
// mudou depois dela; o DaVinci: quem está logado e o disponível ao vivo. O relógio da tela é o do teste, e a
// aba está à vista (o jsdom diz document.hidden sem isso).
const M300_T0=Date.parse('2026-12-02T21:15:00Z');
const m300Opening=(id,q)=>({id,created_at:'2026-11-05T12:00:00Z',physical_delta:String(q),reserved_delta:'0',reason:'saldo e reserva de abertura',kind:'catalog.bootstrap',depot:'geral',unit_cost:null,orders:[],transferencias:[],manuais:[]});
const m300Anuncio=(sku,estoque)=>({chave_id:`i1|ml|MLB-${sku}|`,chave:{integration_id:'i1',external_id:`MLB-${sku}`,variation_id:null},plataforma:'ml',plataforma_nome:'Mercado Livre',integration_id:'i1',conta:'atlas',equipe:'1',anuncio:`MLB-${sku}`,variacao:'',nome_anuncio:'Mala',sku_anuncio:sku,produto_id:'p-'+sku,produto_sku:sku,produto_nome:'Mala',produto_situacao:'A',estoque_anuncio:estoque,estoque_fonte:'lido',last_sync_status:null,last_sync_at:null,estoque_produto:estoque,situacao:'Vinculado',link_id:null,origem:'automatico',antes_sku:null,sku_diferente:false,virtual_ligado:false,virtual:null,desfeito_a_mao:false,variacoes_nao_lidas:false,status_loja:'active',motivo:null});
async function m300Page({routes={},beforeLoad,consulta,marca=true,stock={'mala.sucata':54,'a900.cd':30,'a900.sp':5},anuncios=[]}={}){
 const clock={t:M300_T0};
 const w={stock:{...stock},reserved:{},moves:{},seq:100,log:[],nextId:10,disponivel:null,me:{name:'harry potter',email:'harry@exemplo.com'},holdNext:null,changesStatus:200,recarregar:false};
 for(const [sku,q] of Object.entries(stock))w.moves[sku]=[m300Opening(++w.nextId,q)];
 const balances=sku=>[{depot:'geral',physical:String(w.stock[sku]),reserved:String(w.reserved[sku]||0),available:String(w.stock[sku]-(w.reserved[sku]||0))}];
 const copy=sku=>({reserved:String(w.reserved[sku]||0),available:String(w.stock[sku]-(w.reserved[sku]||0)),updated_at:'2026-12-02T21:00:00Z'});
 const products=()=>[...JSON.parse(JSON.stringify(p2Rows)),...Object.keys(w.stock).map((sku,i)=>({...m233Row(sku,w.stock[sku],w.stock[sku],{name:`Mala ${sku}`,position:30+i}),balances:balances(sku)}))];
 // Um lançamento no ERP: o saldo muda e entra na rota leve; ligar (S/E/T) também entra nela (M-298).
 w.launch=(sku,delta,created_at='2026-12-02T21:15:20Z')=>{const m={...m300Opening(++w.nextId,delta),created_at,reason:'Espelho do Bling',kind:'bling.mirror'};w.moves[sku].push(m);w.stock[sku]+=delta;w.log.push({seq:++w.seq,sku});return m;};
 w.link=(sku,m,manual)=>{m.manuais.push({tipo:'saida',quantidade:String(Math.abs(Number(m.physical_delta))),observacao:'',quem:'harry potter',lancada_em:'2026-12-02T21:15:12+00:00',...manual});w.log.push({seq:++w.seq,sku});};
 w.linkT=(sku,m,t)=>{m.transferencias.push({quantidade:String(Math.abs(Number(m.physical_delta))),observacao:'cd --> sp',lancada_em:'2026-12-02T21:15:12+00:00',...t});w.log.push({seq:++w.seq,sku});};
 const ctx=await p2Page({products:products(),consulta,beforeOpen:tabelaEstoqueLigada,beforeLoad:win=>{win.Date.now=()=>clock.t;Object.defineProperty(win.document,'hidden',{value:false,configurable:true});if(beforeLoad)beforeLoad(win);},routes:{
  '/api/erp-local/state':()=>({body:{products:products(),categories:p2Categories,deposits:[{id:'geral',name:'Geral'}],orders:[],purchases:[],movements:[],events:[],accounts:[],...(consulta?{consulta}:{})}}),
  '/api/erp-local/stock-movements':(_,c)=>{
   const sku=new URL(c.url,'http://x').searchParams.get('sku');if(!(sku in w.stock))return m254Moves(_,c);
   const items=JSON.parse(JSON.stringify([...w.moves[sku]].reverse())),deltas=items.map(m=>Number(m.physical_delta));
   return {body:{items,total:items.length,bling:copy(sku),reserving:[],entries:String(deltas.filter(x=>x>0).reduce((a,b)=>a+b,0)),exits:String(-deltas.filter(x=>x<0).reduce((a,b)=>a+b,0)),sku,depot:''}};
  },
  // A resposta é a do momento do pedido; holdNext segura só a próxima (chega depois, já velha).
  '/api/erp-local/stock-changes':async(_,c)=>{
   const desde=new URL(c.url,'http://x').searchParams.get('desde'),n=Number(desde);
   const reply=w.changesStatus!==200?{status:w.changesStatus,body:{code:'stock_changes_unavailable',message:'Mudanças de saldo indisponíveis.'}}
    :desde===null?{body:{marca:w.seq,itens:[]}}
    :w.recarregar||!(n<=w.seq)||n<100?{body:{recarregar:true}}
    :{body:{marca:w.seq,itens:[...new Set(w.log.filter(l=>l.seq>n).map(l=>l.sku))].sort().map(sku=>({sku,balances:balances(sku),bling:copy(sku)}))}};
   const hold=w.holdNext;w.holdNext=null;if(hold)await hold;
   return reply;
  },
  '/api/erp-local/anuncios':()=>({body:{rows:JSON.parse(JSON.stringify(anuncios)),total:anuncios.length,fora_da_lista:0,offset:0,contas_visiveis:[],plataformas:['ml'],contas:['atlas'],equipes:['1'],copia:{captured_at:'2026-12-02T21:00:00Z'}}}),
  '/api/auth/me':()=>({body:w.me}),
  '/api/estoque/disponivel':(_,c)=>typeof w.disponivel==='function'?w.disponivel(c):w.disponivel||{status:404,body:{detail:'Not Found'}},
  ...routes,
 }});
 const {dom,document:d}=ctx;
 Object.assign(ctx,{w,clock,win:dom.window,
  run:async(code,n=20)=>{const r=dom.window.eval(code);await tick(n);return r;},
  poll:()=>ctx.run('stockChangesPoll()'),
  read:()=>ctx.run('loadSideStock(true)'),
  tickAt:async ms=>{clock.t+=ms;await ctx.run('stockTick()');await new Promise(r=>setTimeout(r,2));await tick(20);},
  cell:sku=>d.querySelector(`.product-list .p2-split-list [data-stock-side="${sku}"]`)?.textContent,
  facts:()=>[...d.querySelectorAll('.p2-side .p2-fact+.p2-fact strong')].map(e=>e.textContent),
  lines:()=>[...d.querySelectorAll('.p2-side table.p2-moves tbody tr')].map(tr=>[...cellsOf(tr),tr.hasAttribute('data-provisorio')]),
  notice:()=>d.getElementById('notice').textContent,
  saved:()=>JSON.parse(dom.window.sessionStorage.getItem('erp.produtos2.provisorios')||'{"entries":{},"groups":{}}'),
  open:async sku=>{d.querySelector(`[data-stock-side="${sku}"]`).click();await tick(20);},
  send:async(kind,q,obs='')=>{
   const id=kind==='saida'?'p2-saida':'p2-include';
   if(!d.getElementById(`${id}-dialog`))d.querySelector(`.p2-side [data-stock-${kind==='saida'?'saida':'include'}]`).click();
   const form=d.querySelector(`#${id}-form`);field(form,'quantidade').value=String(q);field(form,'observacao').value=obs;ctx.submit(form);await tick(20);return form;
  },
 });
 if(marca){await ctx.run('refresh()');await ctx.run('stockTick()');}
 return ctx;
}
const m300Ok=(numero,extra={})=>body=>({body:{id:'s-'+numero,sku:body.sku,quantidade:body.quantidade,estado:'ok',texto:'Saída lançada.',numero,lancada_em:'2026-12-02T21:15:12+00:00',...extra}});

test('M-300 itens 1, 2 e 7: Saída ok — na hora, a lista 0 e o painel 54, 54, 0, 0, 0 com "02/12/2026 18:15 | — | 54 | harry potter" no topo; sem reler o /state; o Excel e o state continuam com o do ERP',async()=>{
 const c=await m300Page({routes:{'/api/estoque/saidas':m300Ok('S1')}});
 await c.open('mala.sucata');
 assert.equal(c.cell('mala.sucata'),'54');assert.deepEqual(c.facts(),['54','0','54','0','54']);
 const states=c.called('/api/erp-local/state').length,moves=c.called('/api/erp-local/stock-movements').length;
 const before=performance.now();await c.send('saida',54);const took=performance.now()-before;
 assert.ok(took<1000,`do ok até a tela: ${Math.round(took)} ms`);
 assert.equal(c.notice(),'Saída lançada.');
 assert.equal(c.cell('mala.sucata'),'0');
 assert.deepEqual(c.facts(),['54','54','0','0','0']);
 assert.deepEqual(c.lines(),[['02/12/2026 18:15','—','54','harry potter',true],['05/11/2026 09:00','54','—','saldo e reserva de abertura',false]]);
 assert.equal(c.called('/api/erp-local/state').length,states,'não relê o /state');
 assert.equal(c.called('/api/erp-local/stock-movements').length,moves+1,'confere o lançamento (o /stock-movements do produto)');
 // A linha é só da tela: o state guarda o do ERP, e a planilha leva o dele.
 assert.equal(c.win.__erp("productAvailable(state.products.find(p=>p.sku==='mala.sucata'))"),54);
 const x=await excelPage(c),file=await x.download();
 assert.equal(String(file.rows.find(r=>r[0]==='mala.sucata')[file.rows[0].indexOf('Estoque')]),'54','fora do Excel');
 // Uma por Idempotency-Key, guardada na sessão.
 const key=c.called('/api/estoque/saidas')[0].headers['Idempotency-Key'];
 assert.deepEqual(Object.keys(c.saved().entries),[key]);
 assert.deepEqual(Object.values(c.saved().entries).map(e=>[e.estado,e.numero,e.nota,e.skus]),[['ok','S1','harry potter',{'mala.sucata':-54}]]);
});

test('M-300: a Observação é a definitiva — "quem · observação" como texto (< e > não viram marcação), na Entrada também; sem o nome (sem a rota de quem está logado) só a observação',async()=>{
 const c=await m300Page({routes:{
  '/api/estoque/saidas':m300Ok('S1'),
  '/api/estoque/entradas':body=>({body:{id:'e1',sku:body.sku,quantidade:body.quantidade,estado:'ok',texto:'',numero:'E3',lancada_em:'2026-12-02T21:16:00+00:00'}}),
 }});
 await c.open('mala.sucata');
 await c.send('saida',4,'<b>avaria</b> "x"');
 const obs=()=>c.document.querySelector('.p2-side tr[data-provisorio] td.p2-obs');
 assert.equal(obs().textContent,'harry potter · <b>avaria</b> "x"');assert.equal(obs().children.length,0,'só texto');assert.equal(obs().title,'harry potter · <b>avaria</b> "x"');
 await c.send('entrada',10,'compra');
 assert.equal(c.notice(),'Entrada lançada.');
 assert.deepEqual(c.lines().filter(l=>l[4]).map(l=>l.slice(0,4)),[['02/12/2026 18:16','10','—','harry potter · compra'],['02/12/2026 18:15','—','4','harry potter · <b>avaria</b> "x"']]);
 assert.equal(c.cell('mala.sucata'),'60');assert.deepEqual(c.facts(),['64','4','60','0','60']);
 // Sem quem está logado: a linha fica só com a observação (a definitiva traz o nome quando vier).
 const s=await m300Page({routes:{'/api/estoque/saidas':m300Ok('S1'),'/api/auth/me':{status:401,body:null}}});
 await s.open('mala.sucata');await s.send('saida',1,'avaria');
 assert.deepEqual(s.lines()[0].slice(2),['1','avaria',true]);
});

const m300Perms=a=>a.length<=1?[a]:a.flatMap((x,i)=>m300Perms([...a.slice(0,i),...a.slice(i+1)]).map(p=>[x,...p]));
test('M-300 itens 2 e 3: em qualquer ordem de chegada (resposta, saldo, lançamento, ligação), com e sem número — nunca 54 de novo, -54 ou duas linhas; confirmado, passa para o que o ERP tem',async()=>{
 for(const numero of [true,false])for(const order of m300Perms(['resposta','saldo','lancamento','ligacao'])){
  const gate=deferred();
  const c=await m300Page({routes:{'/api/estoque/saidas':async body=>{await gate.promise;return m300Ok(numero?'S1':undefined,numero?{}:{numero:undefined,lancada_em:undefined})(body);}}});
  await c.open('mala.sucata');await c.send('saida',54,'avaria');
  let mov=null,ok=false;const world=()=>{if(!mov)mov=c.w.launch('mala.sucata',-54);};
  for(const ev of order){
   if(ev==='resposta'){gate.resolve();await tick(30);ok=true;}
   if(ev==='saldo'){world();await c.poll();}
   if(ev==='lancamento'){world();await c.read();}
   if(ev==='ligacao'){world();c.w.link('mala.sucata',mov,{numero:'S1',observacao:'avaria'});await c.read();}
   const label=`${numero?'com':'sem'} número, ${order.join(' → ')} (depois de ${ev})`;
   assert.equal(c.cell('mala.sucata'),ok?'0':'54',label);
   assert.deepEqual(c.facts(),ok?['54','54','0','0','0']:['54','0','54','0','54'],label);
   assert.equal(c.lines().filter(l=>l[2]==='54').length,ok?1:0,label);
  }
  // A conferência a cada 10 s e a rota leve: a linha dá lugar ao lançamento, na mesma troca.
  for(let i=0;i<3;i++)await c.tickAt(10000);
  const label=`${numero?'com':'sem'} número, ${order.join(' → ')} (no fim)`;
  assert.equal(c.cell('mala.sucata'),'0',label);assert.deepEqual(c.facts(),['54','54','0','0','0'],label);
  assert.deepEqual(c.lines(),[['02/12/2026 18:15','—','54','harry potter · avaria',false],['05/11/2026 09:00','54','—','saldo e reserva de abertura',false]],label);
  assert.deepEqual(c.saved(),{entries:{},groups:{}},label);
 }
});

test('M-300 item 3: sem confirmação, nada (nem o /state nem a rota leve) mexe nos números e nas linhas do produto; o lançamento de outro sentido, menor ou anterior não confirma sem número',async()=>{
 const c=await m300Page({routes:{'/api/estoque/saidas':m300Ok(undefined,{numero:undefined,lancada_em:undefined})}});
 await c.open('mala.sucata');await c.send('saida',10,'avaria');
 assert.equal(c.cell('mala.sucata'),'44');
 // Uma venda de 3 chega pela rota leve e pelo /state: guardada, não mostrada (o painel e a lista ficam).
 c.w.launch('mala.sucata',-3,'2026-12-02T21:14:00Z');await c.poll();
 await c.run('refresh()',30);
 assert.equal(c.cell('mala.sucata'),'44');assert.deepEqual(c.facts(),['54','10','44','0','44']);
 assert.equal(c.win.__erp("productAvailable(state.products.find(p=>p.sku==='mala.sucata'))"),51,'o state guardou o novo');
 // Uma entrada (outro sentido) e uma saída de 9 (menor) depois do clique: não são esta saída.
 c.w.launch('mala.sucata',5);c.w.launch('mala.sucata',-9);await c.tickAt(10000);await c.tickAt(10000);
 assert.equal(c.cell('mala.sucata'),'44');assert.equal(c.lines().filter(l=>l[4]).length,1);
 // A saída de 10, criada depois: confirma; a lista e o painel passam juntos para o ERP (54-3+5-9-10 = 37).
 c.w.launch('mala.sucata',-10);await c.tickAt(10000);await c.tickAt(10000);
 assert.equal(c.cell('mala.sucata'),'37');assert.deepEqual(c.facts(),['59','22','37','0','37']);assert.equal(c.lines().filter(l=>l[4]).length,0);
});

test('M-300 item 3: duas saídas seguidas — a base da 1ª, somadas, saem juntas (e nunca enquanto a 2ª ainda está indo)',async()=>{
 const gate=deferred();let n=0;
 const c=await m300Page({routes:{'/api/estoque/saidas':async body=>{n++;const k=n;if(k===2)await gate.promise;return m300Ok(`S${k}`,{lancada_em:k===1?'2026-12-02T21:15:12+00:00':'2026-12-02T21:16:40+00:00'})(body);}}});
 await c.open('mala.sucata');
 await c.send('saida',10,'a');
 assert.equal(c.cell('mala.sucata'),'44');
 const s1=c.w.launch('mala.sucata',-10);await c.poll();
 assert.equal(c.cell('mala.sucata'),'44');
 await c.send('saida',4,'b');
 assert.equal(c.cell('mala.sucata'),'44','a 2ª ainda indo: a base do 1º clique com a 1ª');
 c.w.link('mala.sucata',s1,{numero:'S1',observacao:'a'});
 const s2=c.w.launch('mala.sucata',-4,'2026-12-02T21:16:41Z');c.w.link('mala.sucata',s2,{numero:'S2',observacao:'b',lancada_em:'2026-12-02T21:16:40+00:00'});
 await c.read();await c.tickAt(10000);await c.tickAt(10000);
 assert.equal(c.cell('mala.sucata'),'44','com a 2ª indo, nada sai');
 assert.deepEqual(c.lines().filter(l=>l[4]).map(l=>l.slice(2,4)),[['10','harry potter · a']]);
 gate.resolve();await tick(30);
 assert.equal(c.cell('mala.sucata'),'40');assert.deepEqual(c.facts(),['54','14','40','0','40']);
 assert.deepEqual(c.lines().filter(l=>l[4]).map(l=>l.slice(0,4)),[['02/12/2026 18:16','—','4','harry potter · b'],['02/12/2026 18:15','—','10','harry potter · a']]);
 await c.tickAt(10000);await c.tickAt(10000);
 assert.equal(c.cell('mala.sucata'),'40');assert.deepEqual(c.facts(),['54','14','40','0','40']);
 assert.deepEqual(c.lines(),[['02/12/2026 18:16','—','4','harry potter · b',false],['02/12/2026 18:15','—','10','harry potter · a',false],['05/11/2026 09:00','54','—','saldo e reserva de abertura',false]]);
});

test('M-300 item 2: a mesma chave (repetir depois de ficar sem resposta) é uma linha só, com a base do 1º clique: nunca -54',async()=>{
 const replies=[new Error('rede')];
 const c=await m300Page({routes:{'/api/estoque/saidas':body=>replies.shift()||m300Ok('S1')(body)}});
 await c.open('mala.sucata');
 let form=await c.send('saida',54,'avaria');
 assert.equal(form.querySelector('.p2-dialog-error').textContent,'Não deu para confirmar. Tente de novo sem mudar nada: a saída não é lançada duas vezes.');
 assert.equal(c.cell('mala.sucata'),'54');assert.deepEqual(Object.values(c.saved().entries).map(e=>e.estado),['enviando'],'a janela guarda a chave: fica indo');
 // Enquanto isso o ERP já tem a saída: a rota leve guarda, a tela fica com o 1º clique.
 c.w.launch('mala.sucata',-54);await c.poll();await c.tickAt(1000);
 assert.equal(c.cell('mala.sucata'),'54');
 form=await c.send('saida',54,'avaria');
 const posts=c.called('/api/estoque/saidas');assert.equal(posts[1].headers['Idempotency-Key'],posts[0].headers['Idempotency-Key']);
 assert.equal(c.cell('mala.sucata'),'0','nunca -54');assert.deepEqual(c.facts(),['54','54','0','0','0']);
 assert.equal(c.lines().filter(l=>l[2]==='54').length,1,'uma linha');
 assert.deepEqual(Object.keys(c.saved().entries),[posts[0].headers['Idempotency-Key']]);
});

test('M-300 item 2: o F5 não perde a linha (sessão do navegador) e ela ainda dá lugar ao lançamento; o que ainda ia ao servidor sai',async()=>{
 const c=await m300Page({routes:{'/api/estoque/saidas':m300Ok('S1')}});
 await c.open('mala.sucata');await c.send('saida',54,'avaria');
 const saved=c.win.sessionStorage.getItem('erp.produtos2.provisorios');
 const f5=await m300Page({beforeLoad:win=>win.sessionStorage.setItem('erp.produtos2.provisorios',saved)});
 assert.equal(f5.cell('mala.sucata'),'0');
 await f5.open('mala.sucata');
 assert.deepEqual(f5.facts(),['54','54','0','0','0']);
 assert.deepEqual(f5.lines()[0],['02/12/2026 18:15','—','54','harry potter · avaria',true]);
 const m=f5.w.launch('mala.sucata',-54);f5.w.link('mala.sucata',m,{numero:'S1',observacao:'avaria'});
 await f5.tickAt(10000);await f5.tickAt(10000);
 assert.deepEqual(f5.lines()[0],['02/12/2026 18:15','—','54','harry potter · avaria',false]);assert.equal(f5.cell('mala.sucata'),'0');
 assert.deepEqual(f5.saved(),{entries:{},groups:{}});
 const sending=JSON.parse(saved);for(const e of Object.values(sending.entries))e.estado='enviando';
 const f5b=await m300Page({beforeLoad:win=>win.sessionStorage.setItem('erp.produtos2.provisorios',JSON.stringify(sending))});
 assert.equal(f5b.cell('mala.sucata'),'54');assert.deepEqual(f5b.saved(),{entries:{},groups:{}});
});

test('M-300 item 2: sem confirmação, cada linha some 10 min depois do 1º clique; o número da que saiu fica até o grupo sair (nunca 54 de novo)',async()=>{
 const c=await m300Page({routes:{'/api/estoque/saidas':m300Ok('S1')}});
 await c.open('mala.sucata');
 await c.send('saida',10,'a');
 await c.tickAt(5*60*1000);
 await c.send('saida',4,'b');
 assert.equal(c.cell('mala.sucata'),'40');assert.equal(c.lines().filter(l=>l[4]).length,2);
 await c.tickAt(5*60*1000-1000);
 assert.equal(c.lines().filter(l=>l[4]).length,2,'9 min 59 s');
 await c.tickAt(1000);
 assert.equal(c.cell('mala.sucata'),'40','o número da 1ª fica na base');
 assert.deepEqual(c.lines().filter(l=>l[4]).map(l=>l[3]),['harry potter · b']);assert.deepEqual(c.facts(),['54','14','40','0','40']);
 await c.tickAt(5*60*1000);
 assert.equal(c.cell('mala.sucata'),'54','o grupo saiu: o que o ERP tem');assert.equal(c.lines().filter(l=>l[4]).length,0);
 assert.deepEqual(c.facts(),['54','0','54','0','54']);assert.deepEqual(c.saved(),{entries:{},groups:{}});
});

test('M-300 item 1: outro estado, recusa ou janela fechada sem resposta — nada muda, com a frase de hoje',async()=>{
 const recusa='Só há 0 disponíveis. A saída de 54, de harry potter, às 18:15, já foi lançada.';
 const replies=[
  {body:{id:'s1',sku:'mala.sucata',quantidade:5,estado:'pendente',texto:'Saída registrada. O DaVinci termina sozinho e avisa se precisar de alguém.',numero:'S1',lancada_em:null}},
  {body:{id:'s2',sku:'mala.sucata',quantidade:5,estado:'falhou',texto:recusa,numero:'S2',lancada_em:null}},
  {body:{id:'s3',sku:'mala.sucata',quantidade:5,estado:'sem_confirmacao',texto:'Não deu para confirmar a saída. Confira o estoque antes de lançar de novo.',numero:'S3',lancada_em:null}},
  {status:422,body:{detail:{code:'sem_disponivel',message:recusa}}},
  new Error('rede'),
 ];
 const c=await m300Page({routes:{'/api/estoque/saidas':()=>replies.shift()}});
 await c.open('mala.sucata');
 for(const [text,error] of [['Saída registrada. O DaVinci termina sozinho e avisa se precisar de alguém.',false],[recusa,true],['Não deu para confirmar a saída. Confira o estoque antes de lançar de novo.',true]]){
  await c.send('saida',5);
  assert.equal(c.notice(),text);assert.equal(c.document.getElementById('notice').classList.contains('error'),error);
  assert.equal(c.cell('mala.sucata'),'54',text);assert.equal(c.lines().filter(l=>l[4]).length,0);assert.deepEqual(c.saved(),{entries:{},groups:{}});
 }
 let form=await c.send('saida',5);
 assert.equal(form.querySelector('.p2-dialog-error').textContent,recusa,'a frase inteira, na janela');
 assert.equal(c.cell('mala.sucata'),'54');assert.deepEqual(c.saved(),{entries:{},groups:{}});
 form=await c.send('saida',5);
 assert.deepEqual(Object.values(c.saved().entries).map(e=>e.estado),['enviando']);
 form.querySelector('[data-dialog-close]').click();await c.tickAt(0);
 assert.deepEqual(c.saved(),{entries:{},groups:{}},'Cancelar: sai');assert.equal(c.cell('mala.sucata'),'54');
});

test('M-300 item 1: Transferir com os dois lados lançados — a origem diminui, o destino aumenta, "cd --> sp" sem nome; cada lado dá lugar ao T7; só a origem lançada (andamento): nada muda',async()=>{
 const out=(body,o={})=>({body:{id:'t1',numero:7,criado_em:'2026-12-02T21:15:12Z',criado_por:'harry potter',observacao:'cd --> sp',estado:'ok',...o,linhas:[{id:'l1',ordem:1,origem:'a900.cd',destino:'a900.sp',quantidade:body.linhas[0].quantidade,custo:null,estado:'ok',texto:'Transferido',saida_status:'ok',entrada_status:'ok',pode_resolver:false,precisa_conferir:false,pode_ja_lancou:false,tentativa:null,...o.linha}]}});
 const replies=[];
 const c=await m300Page({routes:{
  '/api/estoque/transferencias/conferir':body=>({body:{linhas:body.linhas.map(l=>({...l,erros:[]}))}}),
  '/api/estoque/transferencias':body=>(replies.shift()||out)(body),
 }});
 const transfer=async q=>{c.document.querySelector('.p2-side [data-stock-transfer]').click();const form=c.document.querySelector('#p2-transfer-form');c.change(field(form,'tag_destino'),'.sp');field(form,'quantidade').value=String(q);c.submit(form);await tick(40);};
 await c.open('a900.cd');
 assert.deepEqual([c.cell('a900.cd'),c.cell('a900.sp')],['30','5']);
 await transfer(10);
 assert.equal(c.notice(),'Transferência lançada. Os saldos atualizam em alguns minutos.');
 assert.deepEqual([c.cell('a900.cd'),c.cell('a900.sp')],['20','15']);
 assert.deepEqual(c.facts(),['30','10','20','0','20']);
 assert.deepEqual(c.lines()[0],['02/12/2026 18:15','—','10','cd --> sp',true]);
 await c.open('a900.sp');
 assert.deepEqual(c.facts(),['15','0','15','0','15']);assert.deepEqual(c.lines()[0],['02/12/2026 18:15','10','—','cd --> sp',true]);
 const o=c.w.launch('a900.cd',-10),d=c.w.launch('a900.sp',10);c.w.linkT('a900.cd',o,{numero:'T7'});c.w.linkT('a900.sp',d,{numero:'T7'});
 await c.tickAt(10000);await c.tickAt(10000);
 assert.deepEqual([c.cell('a900.cd'),c.cell('a900.sp')],['20','15']);
 assert.deepEqual(c.lines()[0],['02/12/2026 18:15','10','—','cd --> sp',false]);assert.deepEqual(c.saved(),{entries:{},groups:{}});
 // Só a saída da origem lançada: a frase de hoje, nada muda.
 replies.push(body=>out(body,{estado:'andamento',linha:{estado:'andamento',entrada_status:'pendente'}}));
 await c.open('a900.cd');await transfer(3);
 assert.equal(c.notice(),'Transferência lançada. Os saldos atualizam em alguns minutos.');
 assert.deepEqual([c.cell('a900.cd'),c.cell('a900.sp')],['20','15']);assert.equal(c.lines().filter(l=>l[4]).length,0);assert.deepEqual(c.saved(),{entries:{},groups:{}});
});

test('M-300 item 4: a rota leve — a marca antes do /state; troca no lugar só os números que vieram (a lista, o painel relido e o Estoque produto dos Anúncios), sem redesenhar nem ler o /state: foco, menu, janela e a linha ficam',async()=>{
 const c=await m300Page({marca:false,anuncios:[m300Anuncio('mala.sucata',54)]});
 const d=c.document,from=c.calls.length;
 await c.run('refresh()');
 assert.deepEqual(c.calls.slice(from).map(x=>x.url).filter(u=>/stock-changes|\/state$/.test(u)),['/api/erp-local/stock-changes','/api/erp-local/state'],'a marca vem antes do /state');
 await c.run('stockTick()');
 assert.equal(c.called('/api/erp-local/stock-changes').at(-1).url,'/api/erp-local/stock-changes?desde=100');
 await c.open('mala.sucata');
 // Uma janela aberta, o menu Estoque aberto e o foco na busca, com texto.
 d.querySelector('.p2-side [data-stock-include]').click();await tick(10);
 d.querySelector('[data-catalog-menu=stock]').click();
 const search=d.querySelector('#catalog-search [name=query]');search.value='ma';search.focus();
 const row=d.querySelector('[data-stock-side="mala.sucata"]').closest('tr');
 const states=c.called('/api/erp-local/state').length,moves=c.called('/api/erp-local/stock-movements').length;
 c.w.launch('mala.sucata',-3);
 await c.tickAt(5000);
 assert.equal(c.cell('mala.sucata'),'51');assert.equal(d.querySelector('[data-stock-side="mala.sucata"]').closest('tr'),row,'a mesma linha, no mesmo lugar');
 assert.equal(d.activeElement,search);assert.equal(search.value,'ma');
 assert.ok(d.querySelector('#catalog-search .catalog-bar-menu'),'o menu continua aberto');assert.ok(d.getElementById('p2-include-dialog'),'a janela continua');
 assert.deepEqual(c.facts(),['54','3','51','0','51'],'o painel relido');
 assert.equal(c.called('/api/erp-local/state').length,states,'sem ler o /state');assert.equal(c.called('/api/erp-local/stock-movements').length,moves+1);
 assert.equal(c.cell('dg019.ra'),'95','o resto não muda');
 // A aba Anúncios: o Estoque produto do anúncio vinculado troca no lugar.
 d.getElementById('p2-include-dialog').remove();
 d.querySelector('[data-products-view=listings]').click();await tick(20);
 const anuCellOf=()=>{const t=d.querySelector('table.lst-grid'),i=[...t.querySelectorAll('thead th')].findIndex(th=>th.dataset.column==='estoque_produto');return t.querySelector('tbody tr').children[i];};
 assert.equal(anuCellOf().textContent,'54');const tr=anuCellOf().closest('tr');
 c.w.launch('mala.sucata',-4);await c.tickAt(5000);
 assert.equal(anuCellOf().textContent,'47');assert.equal(anuCellOf().closest('tr'),tr);
 assert.equal(c.called('/api/erp-local/anuncios').length,1,'sem reler a lista de anúncios');
});

test('M-300 item 4: a cada 5 s, uma por vez (até 10 s); a resposta pedida antes de um /state e chegada depois não volta o velho nem muda a marca; 404 ou erro — sem aviso, a mesma marca, de novo em 60 s; escondeu, para; voltou, na hora',async()=>{
 const c=await m300Page();
 const polls=()=>c.called('/api/erp-local/stock-changes').filter(x=>x.url.includes('desde=')).length;
 await c.open('mala.sucata');
 let n=polls();
 await c.tickAt(4000);assert.equal(polls(),n,'antes dos 5 s, não');
 await c.tickAt(1000);assert.equal(polls(),n+1,'5 s');
 // Uma por vez: segurada, a seguinte não sai; passados 10 s ela não vale (erro: 60 s).
 const orig=c.win.setTimeout;c.win.setTimeout=(f,ms,...a)=>orig(f,ms===10000?30:ms,...a);
 const held=deferred();c.w.holdNext=held.promise;n=polls();
 await c.tickAt(5000);assert.equal(polls(),n+1);
 await c.tickAt(5000);assert.equal(polls(),n+1,'uma por vez');
 await new Promise(r=>orig(r,60));await tick(10);
 await c.tickAt(5000);assert.equal(polls(),n+1,'passou de 10 s: erro, de novo em 60 s');
 held.resolve();await tick(10);c.win.setTimeout=orig;
 await c.tickAt(55000);assert.equal(polls(),n+2);
 // A resposta pedida antes de um /state e chegada depois: não volta o velho nem muda a marca.
 c.w.launch('mala.sucata',-1);
 const late=deferred();c.w.holdNext=late.promise;await c.tickAt(5000);
 c.w.launch('mala.sucata',-2);await c.run('refresh()');
 const marca=c.win.__erp('scMarca');assert.equal(c.cell('mala.sucata'),'51');
 late.resolve();await tick(20);
 assert.equal(c.cell('mala.sucata'),'51','não volta o 53');assert.equal(c.win.__erp('scMarca'),marca,'nem a marca');
 // 404: sem aviso, a mesma marca, de novo em 60 s.
 c.w.changesStatus=404;c.document.getElementById('notice').hidden=true;n=polls();
 await c.tickAt(5000);assert.equal(polls(),n+1);
 for(let i=0;i<11;i++)await c.tickAt(5000);
 assert.equal(polls(),n+1,'nada antes de 60 s');assert.equal(c.document.getElementById('notice').hidden,true,'sem aviso');assert.equal(c.win.__erp('scMarca'),marca);
 c.w.changesStatus=200;await c.tickAt(5000);assert.equal(polls(),n+2);
 // Escondeu: para. Voltou: na hora.
 Object.defineProperty(c.document,'hidden',{value:true,configurable:true});n=polls();
 await c.tickAt(30000);assert.equal(polls(),n);
 Object.defineProperty(c.document,'hidden',{value:false,configurable:true});c.document.dispatchEvent(new c.win.Event('visibilitychange'));await tick(20);
 assert.equal(polls(),n+1,'voltou: na hora');
});

test('M-300 item 4: recarregar — marca nova e um /state na regra de hoje (modo consulta, sem campo em foco nem janela), até 1 por minuto; o que mudou entre a marca velha e a nova vem com ele',async()=>{
 const c=await m300Page({consulta:{active:true,commands:[]}});
 const states=()=>c.called('/api/erp-local/state').length;
 await c.open('mala.sucata');
 let s=states();
 c.w.recarregar=true;c.w.launch('mala.sucata',-5);
 await c.tickAt(5000);c.w.recarregar=false;await tick(20);
 assert.equal(states(),s+1,'um /state');assert.equal(c.cell('mala.sucata'),'49');
 const urls=c.calls.map(x=>x.url),i=urls.lastIndexOf('/api/erp-local/state');
 assert.equal(urls.slice(0,i).filter(u=>u.startsWith('/api/erp-local/stock-changes')).at(-1),'/api/erp-local/stock-changes','marca nova antes dele');
 // De novo no mesmo minuto: a marca nova, sem /state; as mudanças seguem pela rota leve.
 const from=c.calls.length;
 c.w.recarregar=true;await c.tickAt(5000);c.w.recarregar=false;await c.tickAt(5000);
 assert.equal(states(),s+1,'até 1 por minuto');
 assert.deepEqual(c.calls.slice(from).map(x=>x.url).filter(u=>u.startsWith('/api/erp-local/stock-changes')).map(u=>u.replace(/\d+$/,'N')),['/api/erp-local/stock-changes?desde=N','/api/erp-local/stock-changes','/api/erp-local/stock-changes?desde=N'],'recarregar, a marca nova e segue com ela');
 c.w.launch('mala.sucata',-1);await c.tickAt(5000);assert.equal(c.cell('mala.sucata'),'48','segue com a marca nova');
 // Com um campo em foco, nem depois do minuto.
 const search=c.document.querySelector('#catalog-search [name=query]');search.focus();
 await c.tickAt(60000);assert.equal(states(),s+1,'campo em foco: não');
 search.blur();await c.tickAt(1000);assert.equal(states(),s+2,'a regra de hoje deixou');
});

test('M-300: do ERP até a tela de outra pessoa, até 6 s (a rota leve a cada 5 s)',async()=>{
 const c=await m300Page();
 await c.tickAt(2500);
 c.w.launch('mala.sucata',-7);
 let waited=0;while(c.cell('mala.sucata')!=='47'&&waited<20000){await c.tickAt(1000);waited+=1000;}
 assert.equal(c.cell('mala.sucata'),'47');assert.ok(waited<=6000,`${waited} ms`);
});

test('M-300 item 4: a aba Produto x Anúncio — o Estoque e o número de cada conta das linhas que vieram trocam no lugar (relê a lista dela, até 1 vez a cada 15 s), sem redesenhar nem ler o /state; fora da aba, relê inteira ao voltar',async()=>{
 const contas=[{integration_id:'i1',conta:'atlas',plataforma:'ml',equipe:'1'}];
 let c=null;
 const pxaBody=()=>({plataformas:[],contas,copia:{captured_at:'2026-12-02T21:00:00Z'},rows:[
  {base:'a900',nome:'Mala a900',lotes:['a900.sp'],categoria:'Malas',estoque:c.w.stock['a900.sp'],contas:{}},
  {base:'mala.sucata',nome:'Mala mala.sucata',lotes:['mala.sucata'],categoria:'Malas',estoque:c.w.stock['mala.sucata'],contas:{i1:{numero:c.w.stock['mala.sucata'],anuncios:1,todos_virtual:false}}},
 ]});
 c=await m300Page({routes:{'/api/erp-local/produto-anuncio':()=>({body:pxaBody()})}});
 const d=c.document;
 d.querySelector('[data-products-view=product_ads]').click();await tick(20);
 const cellOf=(base,key)=>{const t=d.querySelector('table.pxa-grid'),i=[...t.querySelectorAll('thead th')].findIndex(th=>th.dataset.column===key);return t.querySelector(`tr[data-pxa-row="${base}"]`).children[i];};
 const contaN=base=>cellOf(base,'plat_ml').querySelector('.pxa-conta-n').textContent;
 assert.equal(cellOf('mala.sucata','estoque').textContent,'54');assert.equal(contaN('mala.sucata'),'54');
 const tr=cellOf('mala.sucata','estoque').closest('tr');
 const busca=d.querySelector('#produto-anuncio-bar [name=query]');busca.value='ma';busca.focus();
 const lidas=()=>c.called('/api/erp-local/produto-anuncio').length,states=c.called('/api/erp-local/state').length,n=lidas();
 // Um SKU que não está em linha nenhuma: nada é relido.
 c.w.launch('a900.cd',-1);await c.poll();await tick(20);
 assert.equal(lidas(),n);
 // Saíram 4 do mala.sucata: relê a lista dela e troca no lugar só o Estoque e o número da conta.
 c.w.launch('mala.sucata',-4);await c.poll();await new Promise(r=>setTimeout(r,5));await tick(20);
 assert.equal(lidas(),n+1);
 assert.equal(cellOf('mala.sucata','estoque').textContent,'50');assert.equal(contaN('mala.sucata'),'50');
 assert.equal(cellOf('mala.sucata','estoque').closest('tr'),tr,'a mesma linha, no mesmo lugar');
 assert.equal(d.activeElement,busca);assert.equal(busca.value,'ma');
 assert.equal(cellOf('a900','estoque').textContent,'5','o resto não muda');
 assert.equal(c.called('/api/erp-local/state').length,states,'sem ler o /state');
 // De novo em menos de 15 s: espera; passados os 15 s, uma releitura só, com as duas mudanças.
 const orig=c.win.setTimeout;let adiada=0;c.win.setTimeout=(fn,ms,...a)=>{if(ms===15000){adiada=ms;ms=20;}return orig(fn,ms,...a);};
 c.w.launch('a900.sp',-2);await c.poll();c.w.launch('a900.sp',-1);await c.poll();await tick(10);
 assert.equal(lidas(),n+1,'ainda não');assert.equal(adiada,15000);
 await new Promise(r=>orig(r,40));await tick(20);c.win.setTimeout=orig;
 assert.equal(lidas(),n+2,'uma só');assert.equal(cellOf('a900','estoque').textContent,'2');
 assert.equal(d.activeElement,busca);
 // Fora da aba: nada é relido agora; ao voltar, a lista inteira, com o número de agora.
 d.querySelector('[data-products-view=products]').click();await tick(20);
 c.w.launch('mala.sucata',-10);await c.poll();await new Promise(r=>setTimeout(r,5));await tick(20);
 assert.equal(lidas(),n+2);
 d.querySelector('[data-products-view=product_ads]').click();await tick(20);
 assert.equal(lidas(),n+3);assert.equal(cellOf('mala.sucata','estoque').textContent,'40');
});

test('M-300 item 6: a janela da Saída mostra o disponível ao vivo ("…" lendo; sem a rota, com erro ou 6 s, o do painel; a resposta atrasada não vale); a da Entrada, o saldo atual (fisico); não toca no digitado nem barra o envio; recusou, a frase inteira e lê de novo',async()=>{
 const recusa='Só há 0 disponíveis. A saída de 54, de harry potter, às 18:15, já foi lançada.';
 const c=await m300Page({routes:{'/api/estoque/saidas':{status:422,body:{detail:{code:'sem_disponivel',message:recusa}}}}});
 const d=c.document,live=(o={})=>({body:{sku:'mala.sucata',fisico:54,reservado:0,disponivel:0,lido_em:'2026-12-02T21:20:00+00:00',...o}});
 const info=id=>d.querySelector(`#${id}-form .p2-dialog-info`).textContent,close=id=>d.querySelector(`#${id}-form [data-dialog-close]`).click();
 c.w.disponivel=live();
 await c.open('mala.sucata');
 d.querySelector('.p2-side [data-stock-saida]').click();
 assert.equal(info('p2-saida'),'mala.sucata · disponível …');
 await tick(10);assert.equal(info('p2-saida'),'mala.sucata · disponível 0','o da leitura ao vivo (o painel diz 54)');
 assert.deepEqual(c.called('/api/estoque/disponivel').map(x=>[x.url,x.method,x.credentials]),[['/api/estoque/disponivel?sku=mala.sucata','GET','same-origin']]);
 const form=d.querySelector('#p2-saida-form');field(form,'quantidade').value='54';field(form,'observacao').value='avaria';
 c.w.disponivel=live({disponivel:3});c.submit(form);await tick(30);
 assert.equal(c.called('/api/estoque/saidas').length,1,'não barra o envio');
 assert.equal(form.querySelector('.p2-dialog-error').textContent,recusa,'a frase inteira');
 assert.equal(c.called('/api/estoque/disponivel').length,2,'lê de novo');assert.equal(info('p2-saida'),'mala.sucata · disponível 3');
 assert.deepEqual([field(form,'quantidade').value,field(form,'observacao').value],['54','avaria'],'não toca no digitado');
 close('p2-saida');
 // Entrada: o saldo atual é o fisico.
 c.w.disponivel=live({fisico:60,disponivel:60});
 d.querySelector('.p2-side [data-stock-include]').click();assert.equal(info('p2-include'),'mala.sucata · saldo atual …');
 await tick(10);assert.equal(info('p2-include'),'mala.sucata · saldo atual 60');close('p2-include');
 // Sem a rota (404) e com erro (503): o do painel.
 for(const reply of [{status:404,body:{detail:'Not Found'}},{status:503,body:{detail:{code:'saldo_indisponivel',message:'Não consegui conferir o saldo agora. Tente de novo.'}}},new Error('rede')]){
  c.w.disponivel=()=>{if(reply instanceof Error)throw reply;return reply;};
  d.querySelector('.p2-side [data-stock-saida]').click();await tick(10);
  assert.equal(info('p2-saida'),'mala.sucata · disponível 54',String(reply.status||reply.message));close('p2-saida');
 }
 // 6 s sem resposta: o do painel; a resposta que chega depois não vale.
 const orig=c.win.setTimeout;c.win.setTimeout=(f,ms,...a)=>orig(f,ms===6000?30:ms,...a);
 const slow=deferred();c.w.disponivel=async()=>{await slow.promise;return live({disponivel:1});};
 d.querySelector('.p2-side [data-stock-saida]').click();await tick(5);
 assert.equal(info('p2-saida'),'mala.sucata · disponível …');
 await new Promise(r=>orig(r,60));await tick(10);
 assert.equal(info('p2-saida'),'mala.sucata · disponível 54','6 s: o do painel');
 slow.resolve();await tick(10);assert.equal(info('p2-saida'),'mala.sucata · disponível 54','a atrasada não vale');
 c.win.setTimeout=orig;
});

// M-294 (02/12/2026): a Prioridade do produto — no cadastro (grupo VENDA, logo depois da Tag de envio) e na
// lista (coluna do Layout com "Filtrar", e o Excel). O DaVinci de mentira faz o que a M-292 combinou: GET
// /api/produto-regras/{sku} com prioridade_estoque ("sp", sem o ponto) e prioridade_opcoes (as OUTRAS tags de
// venda do número); PUT só com prioridade_estoque, guardada pelo número sem a tag; POST /lista com
// prioridade_estoque em cada código (null no kit, no inativo e no produto da própria tag). Nada sai daqui.
const tagM294=sku=>{const s=String(sku).toLowerCase();return s.includes('+')?null:['.ci','.pi','.ra','.sa','.sp'].find(t=>s.length>t.length&&s.endsWith(t))||null;};
const produtoM294=(sku,extra={})=>fullProduct({sku,name:`Uranyx ${sku}`,category:{version:1,id:'c3',path:[{name:'Celular'}]},price_table:null,...extra});
const regrasM294=(sku,extra={})=>({...regrasVazias,sku,sku_base:String(sku).split('+').map(p=>p.replace(/\.(cd|ci|pi|ra|sa|sp|us)$/,'')).join('+'),centro_custo_id:null,centro_custo:null,centro_custo_herdado:{id:'CEL',nome:'Celular'},centro_custo_origem:'da categoria Celular',linha:null,cor_id:null,cor:null,prioridade_estoque:null,prioridade_opcoes:[],...extra});
const opcaoM294=(tag,sku,estoque,ativo=true)=>({tag,sku,estoque,ativo});
// A ordem de VENDA desde a M-358 (03/12/2026): 8 caixas, com o NCM entre Condição de venda e DUIMP padrão. A
// Tag de envio e a Prioridade ficam na aba Envio.
const VENDA_M358=['centro_custo','categoria','categoria_venda','condicao','custo','condicao_especial','ncm','duimp_padrao'];
// O cadastro (menusEditor) com o PUT da prioridade como o servidor: guarda a escolha (sem o ponto) e devolve
// null no produto da própria tag. `recusa` = a recusa do PUT; `segurar` / `segurarPut` = uma promessa que os
// GETs / o PUT esperam.
async function prioridadeEditor(product,rules,{consulta,others}={}){
  const e=await menusEditor(product,{rules,consulta,others});
  const inner=e.w.fetch;Object.assign(e,{puts:[],recusa:null,segurar:null,segurarPut:null});
  e.w.fetch=async(url,options={})=>{
    const path=String(url).split('?')[0],method=options.method||'GET';
    if(path.startsWith('/api/produto-regras/')&&path!=='/api/produto-regras/lista'){
      if(method==='GET'&&e.segurar)await e.segurar;
      const body=options.body?JSON.parse(options.body):{};
      if(method==='PUT'&&'prioridade_estoque' in body){
        e.puts.push({path,body});
        if(e.segurarPut)await e.segurarPut;
        if(e.recusa)return {ok:false,status:e.recusa.status,json:async()=>JSON.parse(JSON.stringify(e.recusa.body))};
        const g=body.prioridade_estoque?String(body.prioridade_estoque).replace(/^\./,'').toLowerCase():null,atual=decodeURIComponent(path.slice('/api/produto-regras/'.length));
        e.data.prioridade_estoque=g&&tagM294(atual)==='.'+g?null:g;
      }
    }
    return inner(url,options);
  };
  e.gets=()=>e.calls.filter(c=>c.method==='GET'&&c.path.startsWith('/api/produto-regras/')).length;
  // [tag, o texto da direita, marcada, desligada]
  e.tags=()=>[...e.cell('prioridade').querySelectorAll('[data-p2-menu-opcao]')].map(i=>[i.closest('label').querySelector('span').textContent,i.closest('label').querySelector('.p2-menu-estoque')?.textContent??null,i.checked,i.disabled]);
  e.marcarTag=async tag=>{const i=[...e.cell('prioridade').querySelectorAll('[data-p2-menu-opcao]')].find(i=>i.dataset.p2MenuOpcao===tag);assert.ok(i,`opção ${tag}`);i.click();await ticks(10);};
  return e;
}

test('M-294: Prioridade right after Tag de envio — the Tag de envio box without the asterisk, ".sp" from the GET, "—" in the product of the tag itself; the menu read again when it opens, A–Z with the stock in grey and the footer',async()=>{
  const e=await prioridadeEditor(produtoM294('dg054.ci'),regrasM294('dg054.ci',{prioridade_estoque:'sp',prioridade_opcoes:[opcaoM294('.sp','dg054.sp',155)]}));
  // M-358 (03/12/2026): as duas caixas na aba Envio, fora de VENDA.
  const campos=g=>[...e.document.querySelectorAll(`.product-group[data-grupo=${g}] .product-group-cells>[data-campo]`)].map(c=>c.dataset.campo);
  assert.deepEqual(campos('envio'),['tag_envio','prioridade']);assert.deepEqual(campos('venda'),VENDA_M358);
  const cell=e.cell('prioridade');assert.ok(cell.classList.contains('product-head-cell'));
  assert.equal(cell.querySelector('label.p2-menu-cell').firstChild.textContent,'Prioridade','sem asterisco');
  const box=e.caixa('prioridade');
  assert.ok(box.classList.contains('p2-menu-caixa'));assert.equal(box.type,'button');assert.equal(box.name,'','fora do "Salvar produto"');
  assert.ok(box.querySelector('svg.p2-menu-seta'),'a seta, como a Tag de envio');
  assert.equal(box.hasAttribute('data-p2-obrigatorio'),false,'não é obrigatório');
  assert.equal(box.textContent,'.sp');assert.ok(!box.classList.contains('is-herdado'));assert.equal(box.disabled,false);
  assert.equal(box.title,'O sistema envia primeiro a tag escolhida');
  // O menu relê o GET agora (o estoque de agora) e mostra as outras tags do número, com o rodapé.
  const antes=e.gets(),menu=await e.abrir('prioridade');
  assert.equal(e.gets(),antes+1,'lido ao abrir');
  assert.equal(menu.getAttribute('data-p2-menu-box'),'prioridade');
  assert.deepEqual(e.tags(),[['.sp','155 em estoque',true,false]]);
  const rodape=menu.querySelector('.p2-menu-rodape');
  assert.equal(rodape.textContent,'Só aparecem as tags que este produto tem. Desmarcar deixa sem prioridade.');
  assert.equal(rodape,menu.lastElementChild,'no fim do menu');
  assert.equal(menu.querySelector('input:not([type=checkbox]),textarea'),null);
  e.caixa('prioridade').click();await ticks();assert.equal(e.document.querySelector('[data-p2-menu-box]'),null,'de novo, fecha');
  assert.equal(e.puts.length,0,'abrir não grava');
  // dg054.sp: a .sp é a dele, então "—" (o DaVinci devolve null) e o menu com a .ci.
  const sp=await prioridadeEditor(produtoM294('dg054.sp'),regrasM294('dg054.sp',{prioridade_estoque:null,prioridade_opcoes:[opcaoM294('.ci','dg054.ci',117)]}));
  assert.equal(sp.caixa('prioridade').textContent,'—');assert.ok(sp.caixa('prioridade').classList.contains('is-herdado'),'em cinza, como a Tag de envio sem tag');
  assert.equal(sp.caixa('prioridade').disabled,false);
  await sp.abrir('prioridade');assert.deepEqual(sp.tags(),[['.ci','117 em estoque',false,false]]);
});

test('M-294: mark, swap and unmark — saved at once with only prioridade_estoque, for the whole number; stock 0 can be marked, thousands with a dot, A–Z',async()=>{
  const e=await prioridadeEditor(produtoM294('a001.pi'),regrasM294('a001.pi',{prioridade_opcoes:[opcaoM294('.sp','a001.sp',1227),opcaoM294('.ci','a001.ci',0),opcaoM294('.ra','a001.ra',8)]}));
  assert.equal(e.caixa('prioridade').textContent,'—');
  await e.abrir('prioridade');
  assert.deepEqual(e.tags(),[['.ci','0 em estoque',false,false],['.ra','8 em estoque',false,false],['.sp','1.227 em estoque',false,false]],'A–Z, com 0 também marcável e milhar com ponto');
  await e.marcarTag('.ci');
  assert.deepEqual(e.puts,[{path:'/api/produto-regras/a001.pi',body:{prioridade_estoque:'ci'}}],'só a chave dela, sem o ponto');
  const put=e.calls.find(c=>c.method==='PUT');assert.equal(put.credentials,'same-origin');assert.equal(put.url,'/api/produto-regras/a001.pi?categoria=Celular');
  assert.equal(e.caixa('prioridade').textContent,'.ci');assert.equal(e.document.querySelector('[data-p2-menu-box]'),null,'fecha depois de gravar');
  assert.equal(e.notice(),'Prioridade de a001: .ci.');assert.ok(!e.document.getElementById('notice').classList.contains('error'));
  // Marcar outra troca (escolha única).
  await e.abrir('prioridade');assert.deepEqual(e.tags().map(t=>[t[0],t[2]]),[['.ci',true],['.ra',false],['.sp',false]]);
  // Enquanto grava, a caixa já mostra a escolhida e o menu diz "Gravando…".
  let solta;e.segurarPut=new Promise(r=>{solta=r;});
  e.cell('prioridade').querySelector('[data-p2-menu-opcao=".sp"]').click();await ticks();
  assert.equal(e.caixa('prioridade').textContent,'.sp');assert.equal(e.caixa('prioridade').getAttribute('aria-busy'),null);
  assert.match(e.cell('prioridade').querySelector('[data-p2-menu-box]').textContent,/Gravando…/);
  assert.ok([...e.cell('prioridade').querySelectorAll('[data-p2-menu-opcao]')].every(i=>i.disabled),'as caixinhas travam enquanto grava');
  e.segurarPut=null;solta();await ticks(10);
  assert.deepEqual(e.puts.at(-1).body,{prioridade_estoque:'sp'});assert.equal(e.caixa('prioridade').textContent,'.sp');assert.equal(e.notice(),'Prioridade de a001: .sp.');
  // Desmarcar a marcada: sem prioridade.
  await e.abrir('prioridade');await e.marcarTag('.sp');
  assert.deepEqual(e.puts.at(-1).body,{prioridade_estoque:null});
  assert.equal(e.caixa('prioridade').textContent,'—');assert.ok(e.caixa('prioridade').classList.contains('is-herdado'));
  assert.equal(e.notice(),'a001 ficou sem prioridade.');
  assert.equal(e.puts.length,3);assert.equal(e.requests.length,0,'nada no ERP');
});

test('M-294: a tag kept without an active product shows only the tag, to be unmarked; an inactive one not marked cannot be chosen',async()=>{
  const e=await prioridadeEditor(produtoM294('dg054.ci'),regrasM294('dg054.ci',{prioridade_estoque:'ra',prioridade_opcoes:[opcaoM294('.sp','dg054.sp',155),opcaoM294('.ra','dg054.ra',null,false)]}));
  assert.equal(e.caixa('prioridade').textContent,'.ra');
  await e.abrir('prioridade');
  assert.deepEqual(e.tags(),[['.ra',null,true,false],['.sp','155 em estoque',false,false]],'a .ra só com a tag, marcada, para desmarcar');
  await e.marcarTag('.ra');
  assert.deepEqual(e.puts.map(p=>p.body),[{prioridade_estoque:null}]);assert.equal(e.caixa('prioridade').textContent,'—');
  const outra=await prioridadeEditor(produtoM294('dg054.ci'),regrasM294('dg054.ci',{prioridade_estoque:'sp',prioridade_opcoes:[opcaoM294('.sp','dg054.sp',155),opcaoM294('.ra','dg054.ra',null,false)]}));
  await outra.abrir('prioridade');
  assert.deepEqual(outra.tags(),[['.ra',null,false,true],['.sp','155 em estoque',true,false]]);
  assert.ok(outra.cell('prioridade').querySelector('[data-p2-menu-opcao=".ra"]').closest('label').classList.contains('is-info'));
});

test('M-294: locked (grey, "—", the hint) with no options — kit, simple without another sales tag, .cd; who is not admin sees the value locked; not read or an older DaVinci: locked like the neighbours, without error',async()=>{
  const trava='Só produto simples com o mesmo número em outra tag';
  for(const [sku,kind] of [['dg010.pi+a020.pi','kit'],['z2826','simple'],['a019.cd','simple']]){
    const e=await prioridadeEditor(produtoM294(sku,{kind}),regrasM294(sku,{prioridade_estoque:null,prioridade_opcoes:[]}));
    const box=e.caixa('prioridade');
    assert.equal(box.textContent,'—',sku);assert.ok(box.disabled,sku);assert.ok(box.classList.contains('is-herdado'));
    assert.equal(box.title,trava,sku);
    const antes=e.gets();box.click();await ticks();
    assert.equal(e.document.querySelector('[data-p2-menu-box]'),null,`${sku}: não abre`);assert.equal(e.gets(),antes);
  }
  // Quem não é administrador: vê a tag, travada, com a dica e o "Só o administrador altera.".
  const leitor=await prioridadeEditor(produtoM294('dg054.ci'),regrasM294('dg054.ci',{pode_editar:false,prioridade_estoque:'sp',prioridade_opcoes:[opcaoM294('.sp','dg054.sp',155)]}));
  assert.equal(leitor.caixa('prioridade').textContent,'.sp');assert.ok(leitor.caixa('prioridade').disabled);
  assert.equal(leitor.caixa('prioridade').title,'O sistema envia primeiro a tag escolhida\nSó o administrador altera.');
  // Sem ler do DaVinci: travada como as vizinhas, sem aviso de erro.
  const fora=await menusEditor(produtoM294('dg054.ci'),{rules:regrasM294('dg054.ci'),status:503});
  assert.equal(fora.caixa('prioridade').textContent,'—');assert.ok(fora.caixa('prioridade').disabled);
  assert.equal(fora.caixa('prioridade').title,fora.caixa('cor').title.split('\n').at(-1),'a mesma trava da Cor');
  assert.equal(fora.document.getElementById('notice').classList.contains('error'),false);
  // DaVinci de antes (GET sem os dois campos): travada, sem dica e sem erro.
  const velho=regrasM294('dg054.ci');delete velho.prioridade_estoque;delete velho.prioridade_opcoes;
  const antigo=await prioridadeEditor(produtoM294('dg054.ci'),velho);
  assert.equal(antigo.caixa('prioridade').textContent,'—');assert.ok(antigo.caixa('prioridade').disabled);assert.equal(antigo.caixa('prioridade').title,'');
  assert.equal(antigo.document.getElementById('notice').classList.contains('error'),false);
});

test('M-294: works in modo Consulta; a refusal shows the DaVinci message and the box goes back',async()=>{
  const e=await prioridadeEditor(produtoM294('dg054.ci'),regrasM294('dg054.ci',{prioridade_estoque:'sp',prioridade_opcoes:[opcaoM294('.sp','dg054.sp',155),opcaoM294('.ra','dg054.ra',3)]}),{consulta:{active:true}});
  assert.ok(e.document.querySelector('#product-edit-form.read-only'));assert.equal(e.caixa('prioridade').disabled,false);
  e.recusa={status:400,body:{detail:{code:'prioridade_sem_produto',message:'Não há dg054.ra ativo no Estoque.'}}};
  await e.abrir('prioridade');await e.marcarTag('.ra');
  assert.deepEqual(e.puts.map(p=>p.body),[{prioridade_estoque:'ra'}]);
  assert.equal(e.notice(),'Não há dg054.ra ativo no Estoque.');assert.ok(e.document.getElementById('notice').classList.contains('error'));
  assert.equal(e.caixa('prioridade').textContent,'.sp','a caixa volta ao que era');assert.equal(e.document.querySelector('[data-p2-menu-box]'),null);
  // Sem recusa, grava no modo Consulta (rota do DaVinci).
  e.recusa=null;await e.abrir('prioridade');await e.marcarTag('.ra');
  assert.equal(e.caixa('prioridade').textContent,'.ra');assert.equal(e.notice(),'Prioridade de dg054: .ra.');
});

test('M-294: a late answer — the menu closed (or another product opened) while the options were read stays closed and touches nothing',async()=>{
  const a=produtoM294('dg054.ci'),b=produtoM294('dg115.ci');
  const e=await prioridadeEditor(a,regrasM294('dg054.ci',{prioridade_estoque:'sp',prioridade_opcoes:[opcaoM294('.sp','dg054.sp',155)]}),{others:[b]});
  let solta;e.segurar=new Promise(r=>{solta=r;});
  e.caixa('prioridade').click();await ticks();
  assert.match(e.cell('prioridade').querySelector('[data-p2-menu-box]').textContent,/Carregando/);
  e.document.body.click();await ticks();assert.equal(e.document.querySelector('[data-p2-menu-box]'),null,'clique fora fecha');
  solta();await ticks(10);
  assert.equal(e.document.querySelector('[data-p2-menu-box]'),null,'a resposta atrasada não reabre');assert.equal(e.puts.length,0);
  assert.equal(e.caixa('prioridade').textContent,'.sp');
  // Abriu outro produto com a leitura do menu ainda pendente: o menu não abre nele.
  e.segurar=new Promise(r=>{solta=r;});
  e.caixa('prioridade').click();await ticks();
  e.document.getElementById('product-edit-cancel').click();await ticks();
  e.document.querySelector('[data-edit-product="dg115.ci"]').click();await ticks();
  assert.equal(e.caixa('prioridade').textContent,'…','o outro produto ainda lendo: travada, com "…"');assert.ok(e.caixa('prioridade').disabled);
  solta();await ticks(10);
  assert.equal(e.document.querySelector('[data-p2-menu-box]'),null);assert.equal(e.puts.length,0);
  assert.equal(e.document.querySelector('[data-campo=codigo] input').value,'dg115.ci');
});

// A lista: o número guarda a prioridade (dg052, dg053, dg054 e dg115 com .sp, como no exemplo), um kit, um
// inativo, a z2826 sem tag (ignorada pelo DaVinci: sem resposta) e o dg010 sem prioridade.
const lpM294=(sku,stock,extra={})=>lp(sku,`Uranyx ${sku}`,{balances:[{depot:'geral',physical:String(stock),reserved:'0',available:String(stock)}],...extra});
const rowsM294=()=>[
 lpM294('dg052.ci',4,{position:20}),lpM294('dg052.sp',2,{position:19}),lpM294('dg053.ci',40,{position:18}),lpM294('dg053.sp',0,{position:17}),
 lpM294('dg054.ci',117,{position:16}),lpM294('dg054.sp',155,{position:15}),lpM294('dg115.ci',9,{position:14}),lpM294('dg115.sp',30,{position:13}),
 lpM294('dg010.pi',26,{position:12}),lpM294('dg010.sp',16,{position:11}),
 lp('dg010.pi+a020.pi','Uranyx F105 + Óculos',{kind:'kit',position:10,components:[{sku:'dg010.pi',quantity:'1'},{sku:'a020.pi',quantity:'1'}]}),
 lpM294('dg099.ci',0,{position:9,details:{version:1,status:'inactive'}}),lpM294('dg099.sp',1,{position:8}),
 lpM294('z2826',0,{position:7}),
];
const ordemM294=['dg052.ci','dg052.sp','dg053.ci','dg053.sp','dg054.ci','dg054.sp','dg115.ci','dg115.sp','dg010.pi','dg010.sp','dg010.pi+a020.pi','dg099.ci','dg099.sp','z2826'];
function servidorM294(rows,{semCampo=false}={}){
 const guardada={dg052:'sp',dg053:'sp',dg054:'sp',dg115:'sp',dg099:'sp'},ativo=p=>(p.details?.status||'active')==='active';
 const base=sku=>String(sku).split('+').map(p=>p.replace(/\.(cd|ci|pi|ra|sa|sp|us)$/,'')).join('+');
 const prioridade=sku=>{
  const p=rows.find(x=>x.sku===sku),t=tagM294(sku);if(!p||!t||!ativo(p))return {prioridade_estoque:null,prioridade_opcoes:[]};
  const b=base(sku),g=guardada[b]||null;
  const opcoes=rows.filter(x=>x.sku!==sku&&tagM294(x.sku)&&ativo(x)&&base(x.sku)===b).map(x=>({tag:tagM294(x.sku),sku:x.sku,estoque:Number(x.balances[0].available),ativo:true}));
  return {prioridade_estoque:g&&'.'+g!==t&&opcoes.length?g:null,prioridade_opcoes:opcoes};
 };
 const s={guardada,lists:[],puts:[],listStatus:200,routes:{
  '/api/produto-regras/lista':body=>{
   s.lists.push(body);if(s.listStatus!==200)return {status:s.listStatus,body:{}};
   const vale=body.produtos.filter(i=>i.sku!=='z2826');
   return {body:{produtos:Object.fromEntries(vale.map(i=>[i.sku,{sku_base:base(i.sku),cor:null,condicao_nomes:[],...(semCampo?{}:{prioridade_estoque:prioridade(i.sku).prioridade_estoque})}])),ignorados:['z2826'],pode_editar:true}};
  },
  '/api/produto-regras/*':(body,call)=>{
   const sku=decodeURIComponent(call.path.slice('/api/produto-regras/'.length));
   if(call.method==='PUT'){s.puts.push([sku,body]);if('prioridade_estoque' in body)guardada[base(sku)]=body.prioridade_estoque||null;}
   return {body:regrasM294(sku,prioridade(sku))};
  },
  '/api/pricing/*':{status:404,body:{}},
 }};
 return s;
}
async function prioridadeLista({semCampo=false,listStatus=200}={}){
 const rows=rowsM294(),s=servidorM294(rows,{semCampo});s.listStatus=listStatus;
 const e=await listPage({products:rows,categories:[],routes:s.routes});
 e.s=s;e.textos=key=>ordemM294.map(sku=>e.text(sku,key));
 return e;
}

test('M-294: Prioridade in the Layout after Categoria de venda (M-363: the Tag de envio left), off for everyone at first, 84px and centred — ".sp" or "—" (kit, inactive, the tag itself, no answer)',async()=>{
 const e=await prioridadeLista(),d=e.document;
 assert.ok(!e.heads().includes('Prioridade'),'começa desligada');
 const rows=[...e.layout().querySelectorAll('[data-layout-row]')].map(r=>r.dataset.layoutRow);
 assert.equal(rows[rows.indexOf('sale_category')+1],'prioridade');
 assert.equal(e.layout().querySelector('[data-layout-column=prioridade]').closest('label').textContent,'Prioridade');
 assert.equal(e.layout().querySelector('[data-layout-column=prioridade]').checked,false);
 assert.equal(e.link('prioridade').textContent,'Filtrar');
 e.column('prioridade',true);
 const heads=e.heads();assert.equal(heads[heads.indexOf('Prioridade')+1],'Custo');
 assert.ok(d.querySelector('.product-list col.p2-col-prioridade'));
 assert.ok(e.cell('dg054.ci','prioridade').classList.contains('p2-num'),'centralizada');
 assert.deepEqual(e.textos('prioridade'),['.sp','—','.sp','—','.sp','—','.sp','—','—','—','—','—','—','—']);
 assert.equal(e.cell('dg054.ci','prioridade').title,'.sp');assert.equal(e.cell('dg054.ci','prioridade').querySelector('button,a,input'),null,'só o texto');
 assert.equal(d.querySelector('.product-list table.p2-list').style.minWidth,`${32+280+[110,130,90,130,156,84,110,110].reduce((a,b)=>a+b,0)}px`,'84px na conta da largura');
 // DaVinci de antes (a lista sem o campo) e sem resposta: tudo vazio ("—").
 for(const opcoes of [{semCampo:true},{listStatus:503}]){
  const v=await prioridadeLista(opcoes);v.column('prioridade',true);
  assert.deepEqual(v.textos('prioridade'),ordemM294.map(()=>'—'),JSON.stringify(opcoes));
 }
});

test('M-294: Filtrar on Prioridade — "Com prioridade" with the sales tags inside, "Sem prioridade" and "(em branco)"; only .sp keeps dg052.ci, dg053.ci, dg054.ci and dg115.ci; the Layout lights up',async()=>{
 const e=await prioridadeLista(),d=e.document;
 const box=e.filter('prioridade');
 assert.deepEqual([...box.querySelectorAll(':scope>.catalog-bar-menu-head button')].map(b=>b.textContent),['Marcar todas','Limpar']);
 const linhas=()=>[...e.filter('prioridade').querySelectorAll('.p2-layout-values>label')].map(l=>[l.textContent,l.querySelector('input').checked,l.classList.contains('p2-layout-sub')]);
 // As tags de venda que o Estoque tem (.ci, .pi, .sp; a .cd e as que nenhum produto tem, não), A–Z, dentro de "Com prioridade".
 assert.deepEqual(linhas(),[['Com prioridade',true,false],['.ci',true,true],['.pi',true,true],['.sp',true,true],['Sem prioridade',true,false],['(em branco)',true,false]]);
 e.only('prioridade',['.sp']);
 assert.deepEqual(listed(d),['dg052.ci','dg053.ci','dg054.ci','dg115.ci'],'o exemplo do pedido');
 assert.equal(e.link('prioridade').textContent,'Filtro ligado');assert.ok(d.querySelector('[data-bar-menu=layout]').classList.contains('is-filtered'));
 assert.deepEqual(linhas()[0],['Com prioridade',true,false],'com uma tag marcada, fica marcada');
 // "Com prioridade" desmarca todas as tags; de novo, marca todas.
 e.change(e.filter('prioridade').querySelector('[data-layout-prioridade-com]'),false);
 assert.deepEqual(linhas().slice(0,4).map(l=>l[1]),[false,false,false,false]);assert.deepEqual(listed(d),[]);
 e.change(e.filter('prioridade').querySelector('[data-layout-prioridade-com]'),true);
 assert.deepEqual(linhas().map(l=>l[1]),[true,true,true,true,false,false]);
 assert.deepEqual(listed(d),['dg052.ci','dg053.ci','dg054.ci','dg115.ci']);
 // "Sem prioridade" = as linhas "—"; "(em branco)" = sem resposta do DaVinci.
 e.only('prioridade',['Sem prioridade']);
 assert.deepEqual(listed(d),['dg052.sp','dg053.sp','dg054.sp','dg115.sp','dg010.pi','dg010.sp','dg010.pi+a020.pi','dg099.ci','dg099.sp']);
 assert.equal(linhas()[0][1],false);
 e.only('prioridade',['(em branco)']);assert.deepEqual(listed(d),['z2826']);
 e.all('prioridade');assert.deepEqual(listed(d),ordemM294);
 assert.equal(e.link('prioridade').textContent,'Filtrar');assert.ok(!d.querySelector('[data-bar-menu=layout]').classList.contains('is-filtered'));
 // Sem resposta do DaVinci: as tags, "Sem prioridade" e "(em branco)" (todos caem nele).
 const fora=await prioridadeLista({listStatus:503});
 assert.deepEqual([...fora.filter('prioridade').querySelectorAll('.p2-layout-values>label')].map(l=>l.textContent),['Com prioridade','.ci','.pi','.sp','Sem prioridade','(em branco)']);
 fora.only('prioridade',['(em branco)']);assert.deepEqual(listed(fora.document),ordemM294);
});

test('M-294: marking .ci in dg054.sp swaps the .sp for the whole number — back in the list, dg054.ci is "—" and dg054.sp ".ci"; the Excel has Prioridade after Tag',async()=>{
 const e=await prioridadeLista(),d=e.document;
 e.column('prioridade',true);
 d.querySelector('[data-edit-product="dg054.sp"]').click();await tick(8);
 const caixa=()=>d.querySelector('[data-campo=prioridade] [data-p2-menu]');
 assert.equal(caixa().textContent,'—','dg054.sp: a .sp é a dele');
 caixa().click();await tick(8);
 assert.deepEqual([...d.querySelectorAll('[data-campo=prioridade] [data-p2-menu-opcao]')].map(i=>i.closest('label').textContent),['.ci117 em estoque']);
 d.querySelector('[data-campo=prioridade] [data-p2-menu-opcao=".ci"]').click();await tick(10);
 assert.deepEqual(e.s.puts,[['dg054.sp',{prioridade_estoque:'ci'}]]);
 assert.equal(caixa().textContent,'.ci');assert.equal(d.getElementById('notice').textContent,'Prioridade de dg054: .ci.');
 d.getElementById('product-edit-cancel').click();await tick(8);
 assert.equal(e.s.lists.length,2,'gravou: a lista relê ao voltar');
 assert.equal(e.text('dg054.ci','prioridade'),'—');assert.equal(e.text('dg054.sp','prioridade'),'.ci');
 const x=await excelPage(e),file=await x.download();
 assert.deepEqual(file.rows[0].slice(4,9),['Categoria','Tag','Prioridade','Situação','Preço']);
 const linha=sku=>file.rows.find(r=>r[0]===sku);
 assert.deepEqual(['dg054.ci','dg054.sp','dg053.ci','dg010.pi+a020.pi','dg099.ci','z2826'].map(sku=>linha(sku).slice(5,9)),[
  ['.ci',null,'Ativo',1],['.sp','.ci','Ativo',1],['.ci','.sp','Ativo',1],['.pi',null,'Ativo',1],['.ci',null,'Inativo',1],[null,null,'Ativo',1]],'a tag ou vazia ("—" e sem resposta)');
 assert.match(file.files['xl/worksheets/sheet1.xml'],/<c r="I2" s="2"><v>1<\/v><\/c>/,'o Preço andou uma coluna, com o formato de dinheiro');
});

// M-294 (02/12/2026), item 1: a DUIMP padrão em 1 coluna (perdeu a 2ª) corta o texto longo; a dica começa
// pelo texto inteiro — o guardado ou, em branco, o cinza — e depois vem a de sempre (o mesmo trecho da
// M-276, item 2: depois do merge, estas dicas não mudam).
test('M-294: DUIMP padrão in one column — a long DUIMP is cut in the box, so the hint starts with the whole text (the stored or the grey) and then the hint of today',async()=>{
  const longa='celular importado pela duimp 26BR0001398015-8 e lote 26BR0004444444',herdada=regrasVazias.duimp_herdada,fim='Vale para o código dg053 em todas as tags.';
  assert.equal(longa.length,67);
  // Guardada (67 letras): primeiro ela inteira; depois a dica de hoje.
  const g=await rulesEditor(fullProduct(),{rules:{...regrasVazias,duimp_padrao:longa}});
  assert.equal(g.input('duimp_padrao').value,longa);
  assert.equal(g.input('duimp_padrao').title,`${longa}\nEm branco, vai na nota a da categoria de venda: ${herdada}\n${fim}`);
  // Em branco: o cinza (a da categoria de venda) inteiro primeiro.
  const c=await rulesEditor(fullProduct());
  assert.equal(c.input('duimp_padrao').placeholder,herdada);
  assert.equal(c.input('duimp_padrao').title,`${herdada}\nEm branco, vai na nota a da categoria de venda: ${herdada}\n${fim}`);
  // Com a da Importação: o guardado primeiro; a da Importação na linha dela, como hoje.
  const imp='produto importado pela duimp 26BR0001398015-8';
  const i=await rulesEditor(fullProduct(),{rules:{...regrasVazias,duimp_padrao:longa,duimp_importacao:imp}});
  assert.equal(i.input('duimp_padrao').title,`${longa}\nEm branco, vai na nota a da categoria de venda: ${herdada}\nEste produto tem DUIMP na Importação, que vai na nota no lugar desta: ${imp}\n${fim}`);
  // Sem texto nenhum: a dica de hoje, igual.
  const s=await rulesEditor(fullProduct(),{rules:{...regrasVazias,duimp_herdada:null}});
  assert.equal(s.input('duimp_padrao').title,`Em branco, a nota não leva DUIMP padrão.\n${fim}`);
  // Quem não é administrador: o texto e, no fim, "Só o administrador altera.".
  const v=await rulesEditor(fullProduct(),{rules:{...regrasVazias,duimp_padrao:longa,pode_editar:false}});
  assert.equal(v.input('duimp_padrao').title,`${longa}\nEm branco, vai na nota a da categoria de venda: ${herdada}\n${fim}\nSó o administrador altera.`);
  // Sem ler do DaVinci: a dica de sempre, sem texto.
  const off=await rulesEditor(fullProduct(),{status:502});
  assert.equal(off.input('duimp_padrao').title,'Não consegui ler do DaVinci agora. Feche e abra o produto de novo.');
  // Gravou outra: a dica passa a começar por ela; em branco, volta a começar pelo cinza.
  g.change(g.input('duimp_padrao'),'outra duimp');await ticks();
  assert.equal(g.input('duimp_padrao').title,`outra duimp\nEm branco, vai na nota a da categoria de venda: ${herdada}\n${fim}`);
  g.change(g.input('duimp_padrao'),'');await ticks();
  assert.equal(g.input('duimp_padrao').title,`${herdada}\nEm branco, vai na nota a da categoria de venda: ${herdada}\n${fim}`);
});

// M-358 (03/12/2026): a grade de VENDA com o CSS de verdade — 8 caixas iguais em 8 colunas (a Tag de envio e a
// Prioridade saíram do grupo), uma coluna por caixa; os outros grupos não mudam. Abaixo de 1100px, as regras de
// 4 por linha (2 abaixo de 620px) põem a grade sem a variável. As medidas em pixels (1440, 1100, 1000 e 600px)
// foram conferidas num Chrome de verdade em 03/12/2026.
test('M-358: VENDA grid with the real CSS — 8 equal boxes in 8 columns; the other groups keep theirs; the 4 and 2 per line rules under 1100px do not use it',async()=>{
  const e=await prioridadeEditor(produtoM294('dg054.ci'),regrasM294('dg054.ci',{prioridade_estoque:'sp',prioridade_opcoes:[opcaoM294('.sp','dg054.sp',155)]}));
  const d=e.document,w=d.defaultView;withRealCss(d);
  const grupo=g=>d.querySelector(`.product-group[data-grupo=${g}]>.product-group-cells`),venda=grupo('venda');
  const colunas=el=>w.getComputedStyle(el).getPropertyValue('--p2-colunas').trim();
  assert.deepEqual([...venda.children].map(c=>c.dataset.campo),VENDA_M358);
  for(const c of venda.children)assert.ok(['','auto'].includes(w.getComputedStyle(c).gridColumn),`${c.dataset.campo}: uma coluna`);
  // DESCRIÇÃO e Envio sem valor: as 9 colunas de sempre (o Nome com 2).
  assert.deepEqual(['descricao','dimensoes','certificado','venda','envio'].map(g=>colunas(grupo(g))),['','4','6','8','']);
  assert.match(w.getComputedStyle(d.querySelector('[data-campo=nome]')).gridColumn,/^span 2/);
  const media=[...d.styleSheets].flatMap(s=>[...s.cssRules]).filter(r=>r.media);
  const regraEm=(largura,sel)=>media.filter(m=>m.media.mediaText.replace(/\s/g,'')===largura).flatMap(m=>[...m.cssRules]).find(r=>(r.selectorText||'').split(',').map(s=>s.trim()).includes(sel));
  assert.equal(regraEm('(max-width:1099.98px)','.product-group-cells')?.style.getPropertyValue('grid-template-columns'),'repeat(4,minmax(0,1fr))');
  assert.equal(regraEm('(max-width:619.98px)','.product-group-cells')?.style.getPropertyValue('grid-template-columns'),'repeat(2,minmax(0,1fr))');
  assert.deepEqual(media.flatMap(m=>[...m.cssRules]).filter(r=>/data-grupo=venda|duimp_padrao/.test(r.selectorText||'')).map(r=>r.selectorText),[]);
});

test('C1/C9: preço em massa — o mesmo menu repete com o mesmo operation_key e o replay diz que já tinha sido aplicado; menu aberto não vence, menu novo = chave nova',async()=>{
 const keys=[],replies=[];
 const ctx=await p2Page({routes:{'/api/erp-local/catalog/bulk-price':body=>{keys.push(body.operation_key);const r=replies.shift();if(r)return r;const again=keys.indexOf(body.operation_key)<keys.length-1;return {body:{changed:2,changes:[],replayed:again,message:'Preço alterado em 2 produtos'}};}}});
 const {dom,document:d,pick,change}=ctx,notice=d.getElementById('notice');
 dom.window.confirm=()=>true;
 pick('dg019.ra');pick('dg019.sp');
 const menu=()=>{if(!d.querySelector('[data-bar-menu-box=config]'))d.querySelector('[data-bar-menu=config]').click();return d.querySelector('[data-bar-menu-box=config]');};
 const apply=async()=>{const box=menu();if(!box.querySelector('[data-bulk-on=price]').checked){change(box.querySelector('[data-bulk-on=price]'),true);const a=box.querySelector('[data-bulk-field="price.amount"]');a.value='800';a.dispatchEvent(new dom.window.Event('input',{bubbles:true}));}box.querySelector('[data-bulk-apply]').click();await tick(10);};
 replies.push(new Error('rede'));await apply();
 assert.equal(notice.textContent,uncertainText);assert.ok(notice.classList.contains('error'));
 const box=d.querySelector('[data-bar-menu-box=config]');
 assert.ok(box,'o menu fica aberto para repetir');assert.equal(box.querySelector('[data-bulk-apply]').disabled,false);assert.equal(box.querySelector('[data-bulk-apply]').textContent,'Aplicar aos 2 itens');
 await apply();
 assert.equal(keys[1],keys[0],'mesmo menu, mesmo envio = mesmo operation_key');
 assert.equal(notice.textContent,'Esse preço já tinha sido aplicado (2 códigos): nada foi alterado de novo');
 assert.doesNotMatch(notice.textContent,/Preço alterado/);assert.equal(notice.classList.contains('error'),false);
 assert.equal(d.querySelector('[data-bar-menu-box=config]'),null,'com resposta, o menu fecha');
 // Menu novo, mesmo envio: operation_key NOVO (um preço igual aplicado de propósito é outra operação).
 await apply();
 assert.notEqual(keys[2],keys[0]);assert.equal(notice.textContent,'Preço alterado em 2 códigos');
 // Sem resposta e repetição 10 minutos depois, com o MESMO menu aberto: a mesma chave (o ERP
 // devolve o reajuste de antes, sem aplicar de novo).
 replies.push(new Error('rede'));await apply();
 later(dom,10*60*1000+1);await apply();
 assert.equal(keys[4],keys[3],'menu aberto: a repetição usa a mesma chave mesmo depois de 10 minutos');
 // Fechar o menu depois de ficar sem resposta descarta a chave.
 replies.push({status:503,body:{}});await apply();
 assert.equal(notice.textContent,uncertainText,'5xx sem detalhe');
 assert.equal(Object.keys(pendingKeys(dom)).length,1);
 d.body.click();assert.equal(d.querySelector('[data-bar-menu-box=config]'),null);assert.deepEqual(pendingKeys(dom),{});
 await apply();assert.notEqual(keys[6],keys[5]);
});

test('M-45/M-47: in consulta only the two bulk routes leave the screen; every other ERP write stays refused',async()=>{
 const consulta={active:true,reason:'automático',message:'Modo consulta.',read_posts:['/api/erp-local/price-preview'],writes:['/api/erp-local/catalog/bulk-category','/api/erp-local/catalog/bulk-price']};
 const {dom}=await setup({consulta});
 assert.equal(dom.window.erpConsultaRefuses('POST','/api/erp-local/catalog/bulk-category'),false);
 assert.equal(dom.window.erpConsultaRefuses('POST','/erp/api/erp-local/catalog/bulk-price'),false);
 assert.equal(dom.window.erpConsultaRefuses('POST','/api/erp-local/commands'),true);
 assert.equal(dom.window.erpConsultaRefuses('POST','/api/erp-local/catalog/bulk-price-x'),true);
 assert.equal(dom.window.erpConsultaRefuses('POST','/api/estoque/entradas'),false,'rotas do DaVinci não passam pela trava do ERP');
 const old=await setup({consulta:{...consulta,writes:undefined}});
 assert.equal(old.dom.window.erpConsultaRefuses('POST','/api/erp-local/catalog/bulk-price'),true,'sem a liberação do servidor, continua recusado');
});

// M-231 (02/12/2026): Incluir ▾ → "Copiar produto". As rotas do servidor (M-230) respondidas aqui: a
// prévia sem tag traz as tags (fora de ordem, para conferir o A–Z da tela); com tag, o código novo, as
// peças (kit) e os avisos.
const copyTagsOf=(base,hoje,livres)=>['.us','.cd','.sp','.ra','.ci'].map(tag=>({tag,codigo:base+tag,situacao:tag===hoje?'tag de hoje':livres.includes(tag)?'livre':'já existe'}));
const copyPrevia=(livres=['.cd','.us'])=>body=>{
 const kit=body.sku==='dg019.ra+a001.ra',out={sku:body.sku,nome:'x',prazo_min:15,tags:kit?copyTagsOf('','.ra',livres).map(t=>({...t,codigo:`dg019${t.tag}+a001${t.tag}`})):copyTagsOf(body.sku.replace(/\.[a-z]+$/,''),body.sku.match(/\.[a-z]+$/)[0],livres)};
 if(!body.tag)return {body:out};
 if(!kit)return {body:{...out,tag:body.tag,codigo:body.sku.replace(/\.[a-z]+$/,'')+body.tag,kit:false,avisos:[]}};
 const faltam=body.tag==='.us'?['dg019.us','a001.us']:['dg019.cd'];
 return {body:{...out,tag:body.tag,codigo:`dg019${body.tag}+a001${body.tag}`,kit:true,pecas:[{hoje:'dg019.ra',nova:`dg019${body.tag}`,quantidade:1,existe:!faltam.includes(`dg019${body.tag}`)},{hoje:'a001.ra',nova:`a001${body.tag}`,quantidade:1,existe:!faltam.includes(`a001${body.tag}`)}],avisos:body.tag==='.cd'?['a001.cd já existe com outro nome: Fone antigo.']:[]}};
};
async function copyPage({routes={},me,livres}={}){
 const ctx=await p2Page({me,routes:{'/api/produtos-copiar/previa':copyPrevia(livres),...routes}});
 const {dom,document:d}=ctx;
 ctx.openCopy=()=>{d.querySelector('[data-bar-menu=incluir]').click();d.querySelector('[data-copy-open]').click();return d.getElementById('p2-copy-dialog');};
 ctx.type=(dialog,text)=>{const i=dialog.querySelector('[data-copy-search]');i.value=text;i.dispatchEvent(new dom.window.Event('input',{bubbles:true}));};
 ctx.options=dialog=>[...dialog.querySelectorAll('[data-copy-option]')].map(b=>b.textContent);
 ctx.pickProduct=async(dialog,query,sku)=>{ctx.type(dialog,query);dialog.querySelector(`[data-copy-option="${sku}"]`).click();await tick(6);};
 ctx.pickTag=async(dialog,tag)=>{const r=dialog.querySelector(`[data-copy-tag][value="${tag}"]`);r.checked=true;r.dispatchEvent(new dom.window.Event('change',{bubbles:true}));await tick(6);};
 ctx.tagLabels=dialog=>[...dialog.querySelectorAll('[data-copy-tags] label')].map(l=>[l.textContent,l.querySelector('input').disabled]);
 ctx.go=dialog=>dialog.querySelector('[data-copy-go]');
 ctx.error=dialog=>{const box=dialog.querySelector('.p2-dialog-error');return box.hidden?'':box.textContent;};
 ctx.previas=()=>ctx.calls.filter(c=>c.path==='/api/produtos-copiar/previa');
 ctx.copies=()=>ctx.calls.filter(c=>c.path==='/api/produtos-copiar');
 return ctx;
}
const copyNote='A cópia nasce com estoque 0, sem anúncio e sem EAN próprio. Aparece aqui em até 15 minutos. Só administrador.';

test('M-231: Incluir between Configuração and Selecionar todos; the menu and the empty window send nothing',async()=>{
 const ctx=await copyPage(),{document:d,calls}=ctx,posts=()=>calls.filter(c=>c.method==='POST').length,before=posts();
 const button=d.querySelector('#catalog-search [data-bar-menu=incluir]');
 assert.ok(button.classList.contains('catalog-bar-button'));assert.equal(button.disabled,false);assert.equal(button.title,'');
 assert.equal(button.textContent.trim(),'Incluir');assert.equal(button.querySelectorAll('svg').length,2,'o "+" na frente e a setinha');
 assert.equal(button.closest('.catalog-bar-filter').previousElementSibling.querySelector('[data-bar-menu]').dataset.barMenu,'config','logo depois de Configuração');
 assert.ok(button.closest('.catalog-bar-filter').nextElementSibling.classList.contains('catalog-bar-end'),'antes de Selecionar todos');
 button.click();
 const box=d.querySelector('[data-bar-menu-box=incluir]');
 assert.equal(d.querySelector('[data-bar-menu=incluir]').getAttribute('aria-expanded'),'true');
 assert.equal(box.querySelector('.catalog-bar-menu-title').textContent,'Incluir produto');
 assert.deepEqual([...box.querySelectorAll('button')].map(b=>b.textContent),['Copiar produto']);
 assert.equal(box.querySelector('.catalog-bar-note').textContent,'Cria uma cópia com outra tag de envio.');
 assert.equal(posts(),before,'abrir o menu não grava nada');
 d.querySelector('[data-copy-open]').click();
 assert.equal(d.querySelector('[data-bar-menu-box]'),null,'o menu fecha');
 const dialog=d.getElementById('p2-copy-dialog');
 assert.equal(dialog.querySelector('h2').textContent,'Copiar produto');assert.equal(dialog.getAttribute('aria-label'),'Copiar produto');
 assert.ok(dialog.dataset.idemScope,'a janela tem a sua chave');
 assert.deepEqual([...dialog.querySelectorAll('.p2-copy-field')].map(f=>(f.querySelector('span')||f).firstChild.textContent),['Produto a copiar','Nova tag de envio','Novo código (SKU)']);
 const search=dialog.querySelector('[data-copy-search]'),code=dialog.querySelector('[data-copy-code]');
 assert.equal(search.value,'');assert.equal(search.placeholder,'Buscar por SKU ou nome...');assert.equal(d.activeElement,search);
 assert.equal(dialog.querySelector('[data-copy-options]').hidden,true);
 assert.equal(dialog.querySelector('[data-copy-tags]').children.length,0);
 assert.equal(code.readOnly,true);assert.equal(code.value,'');
 for(const s of ['[data-copy-kit]','[data-copy-note]','[data-copy-none]'])assert.equal(dialog.querySelector(s).hidden,true,s);
 assert.equal(ctx.error(dialog),'');
 assert.deepEqual([...dialog.querySelectorAll('.form-footer button')].map(b=>[b.textContent,b.disabled]),[['Cancelar',false],['Criar cópia',true]]);
 assert.ok(dialog.querySelector('[data-copy-cancel]').classList.contains('secondary'));
 assert.equal(posts(),before,'abrir a janela não grava nada');
 dialog.querySelector('[data-copy-cancel]').click();
 assert.equal(d.getElementById('p2-copy-dialog'),null);assert.equal(posts(),before);
 // Configuração continua abrindo com o próprio menu.
 d.querySelector('[data-bar-menu=config]').click();assert.ok(d.querySelector('[data-bar-menu-box=config]'));
});

test('M-231: only administrators — off with the hint for the others; not knowing who it is, the server refusal shows in the window',async()=>{
 const pessoa={actor:'vendas@exemplo.test',profile:'Seguir',areas:['cadastros','vendas','estoque','financeiro'],admin:false};
 let ctx=await copyPage({me:pessoa});
 let button=ctx.document.querySelector('[data-bar-menu=incluir]');
 assert.equal(button.disabled,true);assert.equal(button.title,'Só administrador');assert.equal(button.closest('.catalog-bar-filter').title,'Só administrador');
 button.click();assert.equal(ctx.document.querySelector('[data-bar-menu-box=incluir]'),null);
 ctx=await copyPage({me:{...pessoa,profile:'Administrador',admin:true}});
 button=ctx.document.querySelector('[data-bar-menu=incluir]');
 assert.equal(button.disabled,false);assert.equal(button.title,'');assert.equal(button.closest('.catalog-bar-filter').title,'');
 // Sem saber quem é (ERP fora da porta de acesso): ligado; o servidor recusa (403) e a janela diz.
 ctx=await copyPage({routes:{'/api/produtos-copiar/previa':{status:403,body:{detail:{code:'admin_only'}}}}});
 assert.equal(ctx.document.querySelector('[data-bar-menu=incluir]').disabled,false);
 const dialog=ctx.openCopy();await ctx.pickProduct(dialog,'dg019','dg019.ra');
 assert.equal(ctx.error(dialog),'Só administrador pode fazer isso.');
 assert.equal(ctx.go(dialog).disabled,true);assert.ok(ctx.document.getElementById('p2-copy-dialog'),'a janela continua aberta');
 assert.equal(ctx.copies().length,0);
});

test('M-231: simple product — search by SKU or name (active, no service, A–Z), the server tags, the new code and Criar cópia',async()=>{
 const ctx=await copyPage({routes:{'/api/produtos-copiar':body=>({body:{codigo:`dg019${body.tag}`,pecas_criadas:[],avisos:[],prazo_min:15}})}});
 const {document:d,dom}=ctx,dialog=ctx.openCopy();
 ctx.type(dialog,'dg019');
 assert.deepEqual(ctx.options(dialog),[`dg019.ra · ${p2Name}`,'dg019.ra+a001.ra · Kit F105','dg019.sp · Uranyx F105 SP'],'ativos (o dg019.ci é inativo), em A–Z');
 assert.equal(dialog.querySelector('[data-copy-options]').hidden,false);
 ctx.type(dialog,'uranyx f105');assert.deepEqual(ctx.options(dialog),[`dg019.ra · ${p2Name}`,'dg019.sp · Uranyx F105 SP'],'pelo nome também');
 ctx.type(dialog,'conserto');assert.deepEqual(ctx.options(dialog),[],'sem serviço');assert.equal(dialog.querySelector('[data-copy-options]').hidden,true);
 ctx.type(dialog,'excluído');assert.deepEqual(ctx.options(dialog),[],'sem excluído');
 ctx.type(dialog,'');assert.deepEqual(ctx.options(dialog),[]);
 assert.equal(ctx.previas().length,0,'buscar não pergunta nada ao servidor');
 await ctx.pickProduct(dialog,'DG019.R','dg019.ra');
 assert.equal(dialog.querySelector('[data-copy-search]').value,`dg019.ra · ${p2Name}`,'escolhido: "SKU · Nome"');
 assert.equal(dialog.querySelector('[data-copy-options]').hidden,true);
 assert.deepEqual(ctx.previas().map(c=>c.body),[{sku:'dg019.ra'}],'ao escolher o produto: {sku}');
 assert.equal(ctx.previas()[0].credentials,'same-origin');
 assert.deepEqual(ctx.tagLabels(dialog),[['.cd',false],['.ci · já existe',true],['.ra · tag de hoje',true],['.sp · já existe',true],['.us',false]],'as tags do servidor em A–Z; a de hoje e as que já existem desligadas');
 assert.equal(dialog.querySelector('[data-copy-note]').textContent,copyNote);assert.equal(dialog.querySelector('[data-copy-note]').hidden,false);
 assert.equal(dialog.querySelector('[data-copy-none]').hidden,true);
 assert.equal(dialog.querySelector('[data-copy-code]').value,'');assert.equal(ctx.go(dialog).disabled,true,'sem tag, desligado');
 await ctx.pickTag(dialog,'.us');
 assert.deepEqual(ctx.previas().map(c=>c.body),[{sku:'dg019.ra'},{sku:'dg019.ra',tag:'.us'}],'ao escolher a tag: {sku, tag}');
 assert.equal(dialog.querySelector('[data-copy-code]').value,'dg019.us','o código novo muda com a tag');
 assert.equal(dialog.querySelector('[data-copy-kit]').hidden,true,'simples: sem composição');
 assert.equal(dialog.querySelector('[data-copy-avisos]').children.length,0);
 assert.deepEqual([ctx.go(dialog).textContent,ctx.go(dialog).disabled],['Criar cópia',false]);
 await ctx.pickTag(dialog,'.cd');assert.equal(dialog.querySelector('[data-copy-code]').value,'dg019.cd');
 assert.equal(ctx.copies().length,0,'nada gravado antes do Criar cópia');
 ctx.go(dialog).click();await tick(8);
 assert.equal(ctx.copies().length,1);
 const [sent]=ctx.copies();
 assert.deepEqual(sent.body,{sku:'dg019.ra',tag:'.cd'});assert.equal(sent.method,'POST');assert.equal(sent.credentials,'same-origin');
 assert.match(sent.headers['Idempotency-Key'],/^[0-9a-f-]{36}$/);
 assert.equal(d.getElementById('p2-copy-dialog'),null,'deu certo: fecha');
 assert.equal(d.getElementById('notice').textContent,'Cópia criada: dg019.cd. Aparece aqui em até 15 minutos.');
 assert.ok(!d.getElementById('notice').classList.contains('error'));
 assert.deepEqual(pendingKeys(dom),{});
 // O prazo é o prazo_min do servidor (60 = "em até 1 hora").
 assert.deepEqual(['15','60','1','120'].map(n=>dom.window.eval(`p2CopyPrazo(${n})`)),['em até 15 minutos','em até 1 hora','em até 1 minuto','em até 2 horas']);
});

test('M-231: kit — the composition with the new tag, the button with the pieces to create and the result with the pieces',async()=>{
 const ctx=await copyPage({livres:['.cd','.us','.sp'],routes:{'/api/produtos-copiar':()=>({body:{codigo:'dg019.cd+a001.cd',pecas_criadas:['dg019.cd'],avisos:['a001.cd já existe com outro nome: Fone antigo.'],prazo_min:15}})}});
 const {document:d}=ctx,dialog=ctx.openCopy();
 await ctx.pickProduct(dialog,'kit f105','dg019.ra+a001.ra');
 assert.equal(dialog.querySelector('[data-copy-kit]').hidden,true,'a composição só vem com a tag');
 await ctx.pickTag(dialog,'.cd');
 const kit=dialog.querySelector('[data-copy-kit]');
 assert.equal(kit.hidden,false);assert.equal(kit.querySelector('strong').textContent,'Composição com a nova tag');
 assert.deepEqual([...kit.querySelectorAll('th')].map(th=>th.textContent),['Peça de hoje','Nova peça','Situação']);
 assert.deepEqual([...kit.querySelectorAll('tbody tr')].map(tr=>[...tr.children].map(td=>td.textContent)),[['dg019.ra','dg019.cd','será criada'],['a001.ra','a001.cd','já existe']]);
 assert.deepEqual([...kit.querySelectorAll('tbody tr td:last-child')].map(td=>td.className),['is-nova','is-existe']);
 assert.equal(kit.querySelector('p').textContent,'As peças que faltam são criadas junto com o kit.');
 assert.equal(dialog.querySelector('[data-copy-code]').value,'dg019.cd+a001.cd');
 assert.deepEqual([...dialog.querySelectorAll('[data-copy-avisos] .p2-tag-warning')].map(p=>p.textContent),['a001.cd já existe com outro nome: Fone antigo.'],'os avisos do servidor embaixo');
 assert.deepEqual([ctx.go(dialog).textContent,ctx.go(dialog).disabled],['Criar cópia e 1 peça',false]);
 await ctx.pickTag(dialog,'.us');
 assert.equal(ctx.go(dialog).textContent,'Criar cópia e 2 peças');assert.equal(dialog.querySelector('[data-copy-avisos]').children.length,0);
 await ctx.pickTag(dialog,'.sp');
 assert.deepEqual([...kit.querySelectorAll('tbody tr td:last-child')].map(td=>td.textContent),['já existe','já existe']);
 assert.equal(kit.querySelector('p'),null,'sem peça faltando, sem a frase');assert.equal(ctx.go(dialog).textContent,'Criar cópia');
 await ctx.pickTag(dialog,'.cd');
 ctx.go(dialog).click();await tick(8);
 assert.deepEqual(ctx.copies().map(c=>c.body),[{sku:'dg019.ra+a001.ra',tag:'.cd'}]);
 assert.equal(d.getElementById('p2-copy-dialog'),null);
 assert.equal(d.getElementById('notice').textContent,'Cópia criada: dg019.cd+a001.cd. Peça criada: dg019.cd. Aparece aqui em até 15 minutos. a001.cd já existe com outro nome: Fone antigo.');
 assert.equal(ctx.dom.window.eval(`p2CopyDoneText({codigo:'k.cd',pecas_criadas:['a.cd','b.cd'],avisos:[],prazo_min:60})`),'Cópia criada: k.cd. Peças criadas: a.cd, b.cd. Aparece aqui em até 1 hora.');
});

test('M-231: no free tag says so and keeps Criar cópia off; a refusal of the preview shows in the window',async()=>{
 const ctx=await copyPage({livres:[]});
 const dialog=ctx.openCopy();
 await ctx.pickProduct(dialog,'dg019.sp','dg019.sp');
 assert.ok(ctx.tagLabels(dialog).every(([,off])=>off),'todas desligadas');
 assert.equal(dialog.querySelector('[data-copy-none]').hidden,false);
 assert.equal(dialog.querySelector('[data-copy-none]').textContent,'Este produto já existe em todas as tags.');
 assert.equal(ctx.go(dialog).disabled,true);
 let conferir=1;
 const refused=await copyPage({routes:{'/api/produtos-copiar/previa':body=>{
  if(body.tag==='.us'&&conferir-->0)return {status:409,body:{detail:{code:'conferir',message:'Não consegui conferir agora. Tente de novo.'}}};
  if(body.tag==='.cd')return {status:409,body:{detail:{code:'ja_existe',message:'Já existe dg019.cd (excluído).'}}};
  return copyPrevia()(body);
 }}});
 const other=refused.openCopy();
 await refused.pickProduct(other,'dg019','dg019.ra');await refused.pickTag(other,'.us');
 assert.equal(refused.error(other),'Não consegui conferir agora. Tente de novo.');assert.equal(refused.go(other).disabled,true,'desligado até conferir sem erro');
 // "Tente de novo": clicar de novo na tag já escolhida pede a conferência outra vez.
 other.querySelector('[data-copy-tag][value=".us"]').click();await tick(6);
 assert.equal(refused.previas().length,3);assert.deepEqual(refused.previas()[2].body,{sku:'dg019.ra',tag:'.us'});
 assert.equal(refused.error(other),'');assert.equal(refused.go(other).disabled,false);
 other.querySelector('[data-copy-tag][value=".us"]').click();await tick(6);
 assert.equal(refused.previas().length,3,'conferida sem erro: clicar de novo não pede de novo');
 await refused.pickTag(other,'.cd');
 assert.equal(refused.error(other),'Já existe dg019.cd (excluído).','a recusa da tag nova');assert.equal(refused.go(other).disabled,true);
 assert.equal(other.querySelector('[data-copy-code]').value,'dg019.cd');
 assert.equal(refused.copies().length,0);
});

test('M-231: an answer of an older choice is ignored (tag and product)',async()=>{
 const gates={};
 const ctx=await copyPage({routes:{'/api/produtos-copiar/previa':async body=>{const key=`${body.sku}${body.tag||''}`;if(gates[key])await gates[key].promise;return copyPrevia()(body);}}});
 const dialog=ctx.openCopy();
 await ctx.pickProduct(dialog,'dg019','dg019.ra');
 gates['dg019.ra.cd']=deferred();
 await ctx.pickTag(dialog,'.cd');
 assert.equal(ctx.go(dialog).disabled,true,'esperando a conferência');
 await ctx.pickTag(dialog,'.us');
 assert.equal(ctx.go(dialog).disabled,false);assert.equal(dialog.querySelector('[data-copy-code]').value,'dg019.us');
 gates['dg019.ra.cd'].resolve();await tick(8);
 assert.equal(dialog.querySelector('[data-copy-code]').value,'dg019.us','a resposta do .cd chegou depois e foi ignorada');
 assert.ok(dialog.querySelector('[data-copy-tag][value=".us"]').checked);
 // Produto: o primeiro escolhido responde depois do segundo.
 gates['dg019.sp']=deferred();
 await ctx.pickProduct(dialog,'dg019.sp','dg019.sp');
 assert.equal(dialog.querySelector('[data-copy-tags]').children.length,0,'trocou o produto: a tag e a conferência saem');
 assert.equal(dialog.querySelector('[data-copy-code]').value,'');assert.equal(ctx.go(dialog).disabled,true);
 await ctx.pickProduct(dialog,'kit','dg019.ra+a001.ra');
 gates['dg019.sp'].resolve();await tick(8);
 assert.deepEqual(ctx.tagLabels(dialog).map(([t])=>t),['.cd','.ci · já existe','.ra · tag de hoje','.sp · já existe','.us']);
 await ctx.pickTag(dialog,'.cd');assert.equal(dialog.querySelector('[data-copy-code]').value,'dg019.cd+a001.cd','as tags são as do kit');
 // Mudar o texto da busca tira o produto escolhido.
 ctx.type(dialog,'dg019.ra+a001.ra · Kit F10');
 assert.equal(dialog.querySelector('[data-copy-tags]').children.length,0);assert.equal(dialog.querySelector('[data-copy-code]').value,'');
 assert.equal(ctx.go(dialog).disabled,true);assert.equal(dialog.querySelector('[data-copy-note]').hidden,true);
 assert.deepEqual(ctx.options(dialog),['dg019.ra+a001.ra · Kit F105']);
});

test('M-231: while sending everything is off (two clicks = one copy); every repeat keeps the key (also after a refusal), a new tag gets another; errors stay in the window',async()=>{
 const gate=deferred(),replies=[
  async()=>{await gate.promise;return new Error('rede');},
  {status:409,body:{detail:{code:'em_andamento',message:'A cópia ainda está sendo feita. Tente de novo.'}}},
  {status:502,body:{}},
  {status:403,body:{detail:{code:'admin_only'}}},
  {status:409,body:{detail:{code:'kit_nao_criado',message:'O kit não foi criado. Falta: dg019.cd. Confira no catálogo.'}}},
  {body:{codigo:'dg019.cd',pecas_criadas:[],avisos:[],prazo_min:15}},
 ];
 const ctx=await copyPage({routes:{'/api/produtos-copiar':async()=>{const r=replies.shift();return typeof r==='function'?r():r;}}});
 const {dom,document:d}=ctx,dialog=ctx.openCopy();
 await ctx.pickProduct(dialog,'dg019','dg019.ra');await ctx.pickTag(dialog,'.us');
 const go=ctx.go(dialog),cancel=dialog.querySelector('[data-copy-cancel]'),fields=dialog.querySelector('[data-copy-fields]');
 go.click();go.click();await tick(4);
 assert.equal(ctx.copies().length,1,'dois cliques = um envio');
 assert.deepEqual([go.disabled,cancel.disabled,fields.disabled,go.textContent],[true,true,true,'Criar cópia'],'tudo desligado enquanto envia');
 cancel.click();assert.ok(d.getElementById('p2-copy-dialog'),'Cancelar desligado');
 const esc=new dom.window.Event('cancel',{cancelable:true});dialog.dispatchEvent(esc);assert.equal(esc.defaultPrevented,true,'o ESC não fecha');
 gate.resolve();await tick(8);
 assert.equal(ctx.error(dialog),'Não deu para confirmar. Tente de novo: a cópia não é feita duas vezes.');
 assert.deepEqual([go.disabled,cancel.disabled,fields.disabled],[false,false,false]);
 assert.ok(d.getElementById('p2-copy-dialog'),'a janela continua aberta');
 const key=ctx.copies()[0].headers['Idempotency-Key'];
 go.click();await tick(8);
 assert.equal(ctx.copies()[1].headers['Idempotency-Key'],key,'repetir = a mesma chave');
 assert.equal(ctx.error(dialog),'A cópia ainda está sendo feita. Tente de novo.');
 go.click();await tick(8);
 assert.equal(ctx.copies()[2].headers['Idempotency-Key'],key);
 assert.equal(ctx.error(dialog),'Não deu para confirmar. Tente de novo: a cópia não é feita duas vezes.','5xx também é "sem confirmar"');
 // Outra tag: outra chave.
 await ctx.pickTag(dialog,'.cd');assert.equal(ctx.error(dialog),'','escolher limpa a mensagem');
 go.click();await tick(8);
 assert.deepEqual(ctx.copies()[3].body,{sku:'dg019.ra',tag:'.cd'});assert.notEqual(ctx.copies()[3].headers['Idempotency-Key'],key,'mudou a tag: chave nova');
 assert.equal(ctx.error(dialog),'Só administrador pode fazer isso.','403 na janela');
 const keyCd=ctx.copies()[3].headers['Idempotency-Key'];
 go.click();await tick(8);
 assert.equal(ctx.copies()[4].headers['Idempotency-Key'],keyCd,'depois de uma recusa, a mesma chave');
 assert.equal(ctx.error(dialog),'O kit não foi criado. Falta: dg019.cd. Confira no catálogo.','a mensagem do servidor');
 assert.ok(d.getElementById('p2-copy-dialog'));assert.equal(go.disabled,false);
 go.click();await tick(8);
 assert.equal(ctx.copies()[5].headers['Idempotency-Key'],keyCd,'depois do "kit não foi criado", a mesma chave: a cópia continua de onde parou');
 assert.equal(d.getElementById('p2-copy-dialog'),null);assert.equal(d.getElementById('notice').textContent,'Cópia criada: dg019.cd. Aparece aqui em até 15 minutos.');
});

test('M-231: the window closed by force while sending — the answer goes to the strip',async()=>{
 const gate=deferred();
 const ctx=await copyPage({routes:{'/api/produtos-copiar':async()=>{await gate.promise;return new Error('rede');}}});
 const {dom,document:d}=ctx,dialog=ctx.openCopy();
 await ctx.pickProduct(dialog,'dg019','dg019.ra');await ctx.pickTag(dialog,'.us');
 ctx.go(dialog).click();await tick(4);
 dialog.dispatchEvent(new dom.window.Event('close'));assert.equal(d.getElementById('p2-copy-dialog'),null);
 gate.resolve();await tick(8);
 assert.equal(d.getElementById('notice').textContent,'Não deu para confirmar. Tente de novo: a cópia não é feita duas vezes.');
 assert.ok(d.getElementById('notice').classList.contains('error'));
});

test('M-231: the copy window and the Incluir item use only colors the ERP already had; .stock-low stays',()=>{
 const css=fs.readFileSync(path.join(assets,'bling-layout.css'),'utf8'),plain=css.replace(/\/\*[\s\S]*?\*\//g,'');
 const start=plain.indexOf('.catalog-bar .catalog-bar-item{'),end=plain.indexOf('.p2-copy-avisos .p2-tag-warning:first-child{');
 assert.ok(start>0&&end>start);
 const block=plain.slice(start,plain.indexOf('}',end)+1);
 for(const color of block.match(/rgb\([^)]*\)|#[0-9a-fA-F]{3,6}\b/g))assert.ok(plain.split(color).length-1>block.split(color).length-1,`cor nova: ${color}`);
 assert.match(plain,/\.stock-low\{color:#b5541c;font-weight:600\}/,'a classe .stock-low fica guardada');
 assert.match(block,/\.p2-copy-kit th\{[^}]*text-transform:none/,'cabeçalho da composição sem maiúsculas');
 assert.match(block,/\.p2-copy-field input\[readonly\]\{background:#f6f7f9/,'código só leitura com fundo cinza');
});

// M-231 (02/12/2026): o aviso "Abaixo do mínimo" saiu da lista (a.ativo tem 5 com mínimo 9: antes tinha).
test('M-231: product list without the low-stock hint, and deleted products stay out',async()=>{
 const {document:d}=await catalogPage();
 assert.deepEqual(listed(d),['d.serv','c.kit','b.zero','a.ativo']);
 assert.equal(d.querySelector('.product-list .stock-low'),null);
 assert.doesNotMatch(d.querySelector('.product-list').textContent,/Abaixo do mínimo/);
 assert.equal(d.querySelector('[data-product-select="a.ativo"]').closest('tr').querySelector('.p2-desc').children.length,1,'só o nome na Descrição');
});

test('M-40: the bar trash sends only the selected products, after confirmation',async()=>{
 // Mudar situação e Incluir tags (do Mais ações) saíram com o painel da direita; a lixeira
 // "Excluir selecionados" passou da linha de ferramentas para o fim da barra.
 const {dom,document:d,requests}=await catalogPage();
 const pick=sku=>{const box=d.querySelector(`[data-product-select="${sku}"]`);box.checked=true;box.dispatchEvent(new dom.window.Event('change',{bubbles:true}));};
 const trash=()=>d.querySelector('#catalog-search [data-product-delete]');
 assert.equal(trash().disabled,true);assert.equal(trash().getAttribute('aria-label'),'Excluir selecionados');
 for(const gone of ['[data-product-status-batch]','[data-product-tags-batch]','[data-price-adjust-open]','[data-product-clone]','#price-adjust','[data-product-density]','[data-product-print]'])assert.equal(d.querySelector(gone),null,gone);
 pick('b.zero');assert.match(barCount(d),/· 1 selecionado$/);
 trash().click();assert.equal(requests.length,0);
 d.querySelector('#product-delete-form [data-dialog-close]').click();assert.equal(requests.length,0);assert.equal(d.querySelector('#product-delete-form'),null);
 trash().click();d.querySelector('#product-delete-form').dispatchEvent(new dom.window.Event('submit',{bubbles:true,cancelable:true}));await new Promise(r=>setImmediate(r));await new Promise(r=>setImmediate(r));
 assert.equal(requests[0].kind,'product.delete');assert.deepEqual(requests[0].payload.items,[{sku:'b.zero',version:0}]);
});

test('service forms show only Envio and Especificações and keep values, and deleted products stay out',async()=>{
 const {dom,document:d,requests}=await catalogPage();
 d.querySelector('[data-edit-product="d.serv"]').click();
 assert.equal(d.querySelector('[data-product-edit-tab=stock]'),null);assert.equal(d.querySelector('[data-product-edit-tab=structure]'),null);assert.equal(d.querySelector('[data-campo=categoria]').innerHTML,'');
 d.querySelector('#product-edit-cancel').click();
 d.querySelector('[data-edit-product="a.ativo"]').click();
 assert.equal(d.querySelector('[name=product_type]'),null);
 fecharCadastro(d,{mexe:true});await ticks();
 assert.equal('type' in requests[0].payload,false);assert.equal(requests[0].payload.data.brand,'Sorriso');
 // M-30: "Excluídos" saiu da Situação; o excluído nunca aparece na lista.
 assert.equal(d.querySelector('[data-product-select="e.del"]'),null);assert.equal(d.querySelector('[data-product-restore]'),null);
});

test('invoice screen lists blockers from the API and never offers production',async()=>{
 const order=ownOrder('P1','A');
 const company={id:'c1',version:1,data:{name:'Empresa <b>',cnpj:'11222333000181',crt:'4',series:1,next_number:7,address:{uf:'SP'}}};
 const invoice={id:'n1',status:'rejected',access_key:'3'.repeat(44),order_id:order.id,company_id:'c1',data:{number:6,series:1,company:'Empresa',recipient:'Cliente <i>',total:'10.00',sefaz_code:'225',sefaz_message:'Falha no Schema'}};
 const {dom,document:d,requests}=await setup({orders:[order],invoicing:{companies:[company],invoices:[invoice]}});
 d.querySelector('nav [data-page=fiscal]').click();
 assert.equal(d.querySelector('[data-invoice-transmit]').disabled,true);assert.match(d.body.textContent,/225 Falha no Schema/);assert.equal(d.querySelector('#content b'),null);assert.match(d.body.textContent,/produção segue fechada/);
 const form=d.querySelector('#invoice-prepare');form.querySelector('[name=order_id]').value=order.id;form.querySelector('[name=company_id]').value='c1';form.dispatchEvent(new dom.window.Event('submit',{bubbles:true,cancelable:true}));await new Promise(r=>setImmediate(r));
 assert.equal(requests[0].kind,'fiscal.invoice.prepare');assert.deepEqual(requests[0].payload,{order_id:order.id,company_id:'c1'});
});

test('readiness panel shows what is proven and never says ready when gates remain',async()=>{
 const report={ready_to_replace:false,done:0,total:1,needs_owner:['labels'],gates:[{id:'labels',area:'Logística',title:'Etiquetas <b>',detail:'Faltam',state:'pending'}]};
 const {dom,document:d}=await setup();
 const fetcher=dom.window.fetch;dom.window.fetch=async(url,options)=>url==='/api/erp-local/readiness'?{ok:true,status:200,json:async()=>report}:fetcher(url,options);
 d.querySelector('nav [data-page=release]').click();await new Promise(r=>setImmediate(r));await new Promise(r=>setImmediate(r));
 assert.match(d.getElementById('content').textContent,/Ainda não é possível desligar o Bling/);assert.equal(d.querySelector('#content td b'),null);
});

test('stock priority rule saves through a command and removal is explicit',async()=>{
 const {dom,document:d,requests}=await setup({stock_priority:[{base:'dg053',lot:'sp'}]});
 d.querySelector('nav [data-page=stock]').click();
 const form=d.querySelector('#priority-rule');form.querySelector('[name=base]').value='a001';form.querySelector('[name=lot]').value='ci';form.dispatchEvent(new dom.window.Event('submit',{bubbles:true,cancelable:true}));await new Promise(r=>setImmediate(r));
 assert.deepEqual(requests[0].payload,{base:'a001',lot:'ci'});
 d.querySelector('[data-priority-remove=dg053]').click();await new Promise(r=>setImmediate(r));
 assert.deepEqual(requests[1].payload,{base:'dg053',lot:null});
});

test('access screen saves a person and a custom profile with its modules',async()=>{
  const {dom,document:d,requests}=await setup({access:{enforced:true,users:[{actor:'ana@x.com',profile:'vendas',active:true}],profiles:{administrador:['vendas'],vendas:['vendas']},areas:['vendas','fiscal']}});
  d.querySelector('[data-menu-target="access"]').click();
  assert.equal(d.querySelector('tbody td').textContent,'ana@x.com');
  const user=d.getElementById('access-user-form');
  user.querySelector('[name=actor]').value='bia@x.com';user.querySelector('[name=profile]').value='vendas';
  user.dispatchEvent(new dom.window.Event('submit',{bubbles:true,cancelable:true}));
  await new Promise(r=>setImmediate(r));
  assert.deepEqual(requests.at(-1).payload,{actor:'bia@x.com',profile:'vendas',active:true});
  const prof=dom.window.document.getElementById('access-profile-form');
  prof.querySelector('[name=name]').value='caixa';prof.querySelector('input[value=fiscal]').checked=true;
  prof.dispatchEvent(new dom.window.Event('submit',{bubbles:true,cancelable:true}));
  await new Promise(r=>setImmediate(r));
  assert.deepEqual(requests.at(-1).payload,{name:'caixa',areas:['fiscal']});
});

test('a restricted person does not see menus of modules outside the profile',async()=>{
  const {document:d}=await setup({me:{actor:'ana@x.com',profile:'expedicao',areas:['expedicao'],admin:false}});
  const hidden=[...d.querySelectorAll('[data-top-menu]')].filter(b=>b.hidden).map(b=>b.dataset.topMenu);
  assert.deepEqual(hidden.sort(),['cadastros','estoque','financeiro','vendas']);
});

test('inbound invoice lines can be linked and the note booked from the screen',async()=>{
  const note={key:'k'.repeat(44),number:'123',series:'1',issued_at:'2026-11-05T10:00:00',environment:'1',authorized:true,status:'pending',supplier:{name:'Fornecedor'},totals:{invoice:'115.00'},items:[{line:1,code:'F-1',name:'Aparelho',quantity:'2',unit:'CX',total:'100.00'}],known:{}};
  const {dom,document:d,requests}=await setup({inbound:{invoices:[note]}});
  d.querySelector('[data-menu-target="inbound"]').click();
  assert.equal(d.querySelectorAll('tbody tr').length,1);
  assert.match(d.querySelector('tbody').textContent,/Fornecedor/);
  d.querySelector('[data-inbound-open]').click();
  assert.match(d.body.textContent,/Faltam vincular 1 itens/);
  d.querySelector('[name=sku][form="inbound-link-1"]').value='demo.aparelho';
  d.querySelector('[name=factor][form="inbound-link-1"]').value='12';
  d.getElementById('inbound-link-1').dispatchEvent(new dom.window.Event('submit',{bubbles:true,cancelable:true}));
  await new Promise(r=>setImmediate(r));
  assert.deepEqual(requests.at(-1).payload,{key:note.key,line:1,sku:'demo.aparelho',factor:'12'});
  const book=dom.window.document.getElementById('inbound-book-form');
  book.dispatchEvent(new dom.window.Event('submit',{bubbles:true,cancelable:true}));
  await new Promise(r=>setImmediate(r));
  assert.equal(requests.at(-1).kind,'inbound.book');
  assert.equal(requests.at(-1).payload.post_stock,true);
});

test('statement suggestion reconciles the exact payment and an unmatched line offers nothing',async()=>{
  const {document:d,requests}=await setup({finance:{accounts:[],installments:[],banks:[{id:'b1',name:'Banco'}],payments:[],matches:[]},statements:{lines:[{bank_id:'b1',line_id:'L1',posted_on:'2026-11-05',amount:'-10.00',memo:'Boleto',matched:false,suggestion:'p1'},{bank_id:'b1',line_id:'L2',posted_on:'2026-11-05',amount:'-20.00',memo:'Outro',matched:false,suggestion:null}]}});
  d.querySelector('[data-menu-target="accounts"]').click();
  assert.equal(d.querySelector('[data-statement-match]').closest('tr').querySelector('td').textContent,'2026-11-05');
  assert.match(d.body.textContent,/Sem baixa correspondente/);
  d.querySelector('[data-statement-match]').click();
  await new Promise(r=>setImmediate(r));
  assert.deepEqual(requests.at(-1).payload,{id:'p1',statement_line:'L1',amount:'-10.00'});
});

test('guides screen opens from the menu with the period form',async()=>{
  const {document:d}=await setup({invoicing:{companies:[]}});
  d.querySelector('[data-menu-target="guides"]').click();
  assert.ok(d.getElementById('guide-report-form'));
  assert.match(d.body.textContent,/nada é pago daqui/);
});

test('multi-company screen adopts a company only after the technical contact exists',async()=>{
  const candidate={cnpj:'11222333000181',name:'Loja',crt:'1',series:1,last_number:9,notes_30_days:3};
  const {document:d,requests}=await setup({multi_company:{candidates:[candidate],technical:null,routes:[],product_types:['mala']}});
  d.querySelector('[data-menu-target="companies"]').click();
  assert.equal(d.querySelector('tbody td').textContent,'11222333000181');
  assert.match(d.querySelector('tbody').textContent,/Falta o responsável técnico/);
  assert.equal(d.querySelector('[data-adopt-company]'),null);
  assert.equal(requests.length,0);
});

test('the clock beside the status changes the situation like in Bling',async()=>{
  const order={id:'o1',status:'reserved',data:{external_id:'P-1',items:[],total:'10',channel:'ml',store:'loja',created_at:'2026-11-09T10:00:00'}};
  const {dom,document:d,requests}=await setup({orders:[order],situations:{names:{'6':'Em aberto','83962':'Verificar Cancelamento'},orders:{}}});
  const base=dom.window.fetch;
  dom.window.fetch=async(url,options)=>String(url).includes('/occurrences')?{ok:true,status:200,json:async()=>({situation_id:6,items:[{id:7,occurred_at:'2026-11-06T13:48:00-03:00',text:'Situação alterada via API v3',actor:'HEISENBERG',situation_id:6,situation:'Em aberto'}]})}:base(url,options);
  d.querySelector('[data-menu-target="orders"]').click();
  d.querySelector('[data-occurrences="o1"]').click();
  await new Promise(r=>setTimeout(r,10));
  const modal=d.querySelector('.occ-modal');
  assert.ok(modal&&modal.textContent.includes('Ocorrências')&&modal.textContent.includes('Situação alterada via API v3'),'histórico de ocorrências');
  const form=d.getElementById('occurrence-form');
  form.querySelector('[name=situation_id]').value='83962';
  form.querySelector('[name=text]').value='Cliente pediu cancelamento';
  form.dispatchEvent(new dom.window.Event('submit',{bubbles:true,cancelable:true}));
  await new Promise(r=>setTimeout(r,10));
  const sent=requests.find(r=>r.kind==='order.occurrence');
  assert.equal(sent.payload.id,'o1');assert.equal(sent.payload.situation_id,83962);assert.equal(sent.payload.text,'Cliente pediu cancelamento');
});

// M-176/M-177 (29/11/2026): sem o "Imprimir etiquetas selecionadas" nem o Rastreio da linha — a caixinha
// marca a venda (para o Excel), a Etiqueta "Disponível" baixa a etiqueta daquela venda e o selo "Ler na
// conta" lê o rastreio dela, que entra na célula.
test('read sales can be picked, the Disponível label prints that sale and tracking is asked per sale',async()=>{
  const {dom,document:d,requests}=await setup({});
  dom.window.fetch=async (url,options)=>{
    if(url==='/api/erp-local/store-sales/lista')return {ok:true,status:200,json:async()=>({total:1,offset:0,items:[{number:'P1',channel:'ml',store_id:'c1',store:'ML',created_at:'2026-11-09',status:'paid',total:'10.00',buyer:'',skus:[],blocked:[],bling_number:'310001',bling_situation:6,etiqueta:'disponivel',rastreio:null}]})};
    if(options?.method==='POST'){requests.push({url,body:JSON.parse(options.body)});return {ok:true,status:200,headers:{get:()=> '0'},json:async()=>({tracking_number:'BR1'}),blob:async()=>new dom.window.Blob(['%PDF'])};}
    return {ok:true,status:200,json:async()=>({})};
  };
  dom.window.URL.createObjectURL=()=> 'blob:x';dom.window.URL.revokeObjectURL=()=>{};
  d.querySelector('[data-menu-target="orders"]')?.click();
  dom.window.eval("salesView='store'");
  d.querySelector('[data-sales-view="store"]').click();
  await new Promise(r=>setTimeout(r,20));
  // As colunas Etiqueta e Rastreamento entram pelo Layout (começam desmarcadas).
  d.querySelector('[data-pv-menu="layout"]').click();
  for(const key of ['etiqueta','rastreamento']){const box=d.querySelector(`[data-pv-column="${key}"]`);box.checked=true;box.dispatchEvent(new dom.window.Event('change',{bubbles:true}));}
  const pick=d.querySelector('[data-pv-pick]');
  pick.checked=true;pick.dispatchEvent(new dom.window.Event('change',{bubbles:true}));
  assert.match(d.querySelector('[data-pv-count]').textContent,/1 pedido · 1 selecionado/);
  d.querySelector('[data-pv-label]').click();
  await new Promise(r=>setTimeout(r,20));
  assert.deepEqual(requests.at(-1),{url:'/api/erp-local/store-sales/labels',body:{items:[{channel:'ml',store:'c1',number:'P1'}]}});
  d.querySelector('[data-pv-rastreio]').click();
  await new Promise(r=>setTimeout(r,20));
  assert.equal(requests.at(-1).url,'/api/erp-local/store-sales/tracking');
  assert.deepEqual(requests.at(-1).body,{channel:'ml',store:'c1',number:'P1'});
  assert.equal(d.querySelector('[data-pv-rastreio]'),null);assert.ok(d.querySelector('main').textContent.includes('BR1'));
});

test('Temu sales from the Bling copy show without labels, tracking or detail',async()=>{
  const {dom,document:d}=await setup({});
  dom.window.fetch=async (url)=>{
    if(url.includes('/store-sales'))return {ok:true,status:200,json:async()=>({total:1,offset:0,items:[{number:'PO-029-1',channel:'temu',store_id:'205925390',store:'Temu · loja 205925390 no Bling',created_at:'2026-11-09',status:'Cópia do Bling',total:'47.93',buyer:'',skus:['a076'],blocked:['Pela cópia do Bling'],bling_number:'303455',bling_situation:15,source:'bling_copy'}]})};
    return {ok:true,status:200,json:async()=>({})};
  };
  d.querySelector('[data-menu-target="orders"]')?.click();
  dom.window.eval("salesView='store'");
  d.querySelector('[data-sales-view="store"]').click();
  await new Promise(r=>setTimeout(r,20));
  assert.ok(d.body.textContent.includes('PO-029-1'));
  // 30/11/2026: o pedido é o da conta; o Número do sistema só aparece se marcado no Layout.
  assert.ok(!d.querySelector('.pv-grid').textContent.includes('303455'));
  // M-176/M-177: com as colunas Etiqueta e Rastreamento à vista, a cópia não tem etiqueta para imprimir
  // nem o selo "Ler na conta" ("—"), e o Cliente não abre a venda.
  d.querySelector('[data-pv-menu="layout"]').click();
  for(const key of ['numero','etiqueta','rastreamento']){const box=d.querySelector(`[data-pv-column="${key}"]`);box.checked=true;box.dispatchEvent(new dom.window.Event('change',{bubbles:true}));}
  assert.ok(d.querySelector('th[data-column="etiqueta"]')&&d.querySelector('th[data-column="rastreamento"]'));
  assert.ok(d.querySelector('th[data-column="numero"]')&&d.querySelector('.pv-grid').textContent.includes('303455'));
  assert.equal(d.querySelector('[data-pv-label]'),null);
  assert.equal(d.querySelector('[data-pv-rastreio]'),null);
  assert.equal(d.querySelector('[data-tracking]'),null);
  assert.equal(d.querySelector('[data-store-sale]'),null);
  assert.ok(d.querySelector('.store-mark[title="Temu"]'));
});

test('order rows show the store mark, store number, Flex and first sale like Bling',async()=>{
  const base={status:'reserved',data:{items:[],total:'10',created_at:'2026-11-09T10:00:00'}};
  const orders=[
    {...base,id:'a',data:{...base.data,external_id:'ML-1',channel:'ml',store:'c',customer_name:'Ana',fulfillment_mode:'flex'}},
    {...base,id:'b',data:{...base.data,external_id:'SH-1',channel:'shopee',store:'s',customer_name:'Bia'}},
    {...base,id:'c',data:{...base.data,external_id:'SH-2',channel:'shopee',store:'s',customer_name:'Bia'}},
  ];
  const {document:d,requests}=await setup({orders});
  d.querySelector('[data-menu-target="orders"]').click();
  const rows=[...d.querySelectorAll('tbody tr')];
  const cell=id=>rows.find(r=>r.textContent.includes(id));
  assert.equal(cell('ML-1').querySelector('.store-mark').title,'Mercado Livre');
  assert.ok(cell('ML-1').querySelector('.flex-pin'));
  assert.ok(cell('ML-1').querySelector('.first-sale'));
  assert.equal(cell('SH-1').querySelector('.store-mark').title,'Shopee');
  assert.equal(cell('SH-1').querySelector('.first-sale'),null);
});


test('stock transfer sends only the transfer fields, and an entry keeps the cost',async()=>{
  const {dom,document:d,requests}=await setup({});
  d.querySelector('nav [data-page=stock]').click();
  const f=d.getElementById('stock-form');
  f.querySelector('[name=type]').value='T';
  f.querySelector('[name=type]').dispatchEvent(new dom.window.Event('change',{bubbles:true}));
  f.querySelector('[name=quantity]').value='2';
  f.querySelector('[name=reason]').value='teste';
  f.dispatchEvent(new dom.window.Event('submit',{bubbles:true,cancelable:true}));
  await new Promise(r=>setTimeout(r,10));
  const transfer=requests.find(r=>r.kind==='stock.transfer');
  assert.ok(transfer&&!('unit_cost' in transfer.payload));
  const g=d.getElementById('stock-form');
  g.querySelector('[name=type]').value='E';
  g.querySelector('[name=type]').dispatchEvent(new dom.window.Event('change',{bubbles:true}));
  g.querySelector('[name=unit_cost]').value='42.5';
  g.querySelector('[name=reason]').value='compra';
  g.dispatchEvent(new dom.window.Event('submit',{bubbles:true,cancelable:true}));
  await new Promise(r=>setTimeout(r,10));
  assert.equal(requests.find(r=>r.kind==='stock.post').payload.unit_cost,'42.5');
  dom.window.close();
});

test('contacts search by e-mail, newest first and export like Bling',async()=>{
  const contacts=[{id:'c1',code:1,version:1,data:{name:'Primeiro',email:'um@exemplo.com',roles:['customer'],status:'active'}},{id:'c2',code:2,version:1,data:{name:'Segundo',email:'dois@exemplo.com',roles:['supplier'],status:'inactive'}}];
  const {dom,document:d}=await setup({contacts});
  d.querySelector('nav [data-page=contacts]').click();
  await new Promise(r=>setImmediate(r));
  assert.ok(d.querySelector('a[href="/api/erp-local/contacts.csv"]'));
  const status=d.getElementById('contacts-status');status.value='recent';status.dispatchEvent(new dom.window.Event('change',{bubbles:true}));
  await new Promise(r=>setImmediate(r));
  const names=[...d.querySelectorAll('[data-edit-contact].contact-name')].map(b=>b.textContent);
  assert.deepEqual(names,['Segundo','Primeiro']);
  const form=d.getElementById('contacts-query');form.querySelector('[name=query]').value='dois@exemplo';
  form.dispatchEvent(new dom.window.Event('submit',{bubbles:true,cancelable:true}));
  await new Promise(r=>setImmediate(r));
  assert.deepEqual([...d.querySelectorAll('[data-edit-contact].contact-name')].map(b=>b.textContent),['Segundo']);
});

test('purchases show internal note, Bling situation names, links and change situation in batch',async()=>{
  const purchases=[{id:'p1',status:'received',version:1,data:{number:'117',supplier:'Fornecedor',total:'10',date:'2026-11-05',items:[],internal_notes:'Pagar na entrega',stock_posted:true,accounts_posted:true}},{id:'p2',status:'partial',version:1,data:{number:'118',supplier:'Outro',total:'5',date:'2026-11-06',items:[]}}];
  const {dom,document:d,requests}=await setup({purchases,inbound:{invoices:[{key:'35261100000000000000550010000001231000001234',number:'123',purchase_id:'p1'}]}});
  d.querySelector('nav [data-page=purchases]').click();
  await new Promise(r=>setImmediate(r));
  const text=d.body.textContent;
  assert.ok(text.includes('Observação interna')&&text.includes('Pagar na entrega'));
  assert.ok(text.includes('Atendido')&&text.includes('Em andamento')&&text.includes('Vinculado')&&text.includes('Não vinculado'));
  const pick=d.querySelector('[data-purchase-select="p2"]');pick.checked=true;pick.dispatchEvent(new dom.window.Event('change',{bubbles:true}));
  await new Promise(r=>setImmediate(r));
  d.querySelector('[data-purchase-batch="cancel"]').click();
  await new Promise(r=>setImmediate(r));
  assert.deepEqual(requests.at(-1).payload,{ids:['p2'],action:'cancel'});
});

test('output notes filter by store, recipient document and situation',async()=>{
  const orders=[{id:'o1',status:'reserved',data:{channel:'ml',store:'Loja A',external_id:'2000-1',items:[{sku:'demo.aparelho',quantity:'1'}],contact:{name:'Ana',document:'52998224725',state:'MG'},total:'10'}},{id:'o2',status:'reserved',data:{channel:'shopee',store:'Loja B',external_id:'261110X',items:[],contact:{name:'Bia',document:'11144477735',state:'SP'},total:'5'}}];
  const invoicing={companies:[],invoices:[{id:'n1',order_id:'o1',status:'authorized',access_key:'K1',updated_at:'2026-11-10T10:00:00',data:{number:'10',series:'1',company:'E',recipient:'Ana',total:'10'}},{id:'n2',order_id:'o2',status:'draft',access_key:'K2',updated_at:'2026-11-10T11:00:00',data:{number:'11',series:'1',company:'E',recipient:'Bia',total:'5'}}]};
  const {dom,document:d}=await setup({orders,invoicing});
  d.querySelector('nav [data-page=fiscal]').click();
  await new Promise(r=>setImmediate(r));
  const store=d.getElementById('fiscal-store');assert.ok(store&&store.options.length===3);
  const search=d.getElementById('invoice-query');search.querySelector('[name=query]').value='529.982';
  search.dispatchEvent(new dom.window.Event('submit',{bubbles:true,cancelable:true}));
  await new Promise(r=>setImmediate(r));
  assert.equal(d.querySelectorAll('[data-invoice-transmit]').length,1);
  d.getElementById('invoice-clear').click();
  await new Promise(r=>setImmediate(r));
  const filters=d.getElementById('invoice-filters');filters.querySelector('[name=status]').value='draft';
  filters.dispatchEvent(new dom.window.Event('submit',{bubbles:true,cancelable:true}));
  await new Promise(r=>setImmediate(r));
  const rows=[...d.querySelectorAll('[data-invoice-transmit]')].map(b=>b.closest('tr').textContent);
  assert.equal(rows.length,1);assert.ok(rows[0].includes('Bia'));
  store.value=store.options[1].value;store.dispatchEvent(new dom.window.Event('change',{bubbles:true}));
});

test('contacts go to the trash, come back and get a seller in batch',async()=>{
  const contacts=[{id:'c1',code:1,version:3,data:{name:'Ana',roles:['customer'],status:'active',birth_date:'1990-'+new Date().toISOString().slice(5,7)+'-20'}},{id:'c2',code:2,version:1,data:{name:'Bia',roles:['customer'],status:'deleted'}}];
  const sellers={sellers:[{id:'v1',contact:{data:{name:'Vendedora'}},data:{}}],commissions:[]};
  const {dom,document:d,requests}=await setup({contacts,sellers});
  d.querySelector('nav [data-page=contacts]').click();
  await new Promise(r=>setImmediate(r));
  assert.deepEqual([...d.querySelectorAll('.contact-name[data-edit-contact]')].map(b=>b.textContent),['Ana']);
  d.querySelector('[data-contact-delete="c1"]').click();
  await new Promise(r=>setImmediate(r));
  assert.equal(requests.at(-1).kind,'contact.delete');assert.deepEqual(requests.at(-1).payload,{id:'c1',version:3});
  const pick=d.querySelector('[data-contact-select="c1"]');pick.checked=true;pick.dispatchEvent(new dom.window.Event('change',{bubbles:true}));
  await new Promise(r=>setImmediate(r));
  d.getElementById('contacts-seller').value='v1';d.getElementById('contacts-seller-apply').click();
  await new Promise(r=>setImmediate(r));
  assert.deepEqual(requests.at(-1).payload,{ids:['c1'],seller_id:'v1'});
  d.getElementById('contacts-birthdays').click();
  await new Promise(r=>setImmediate(r));
  assert.deepEqual([...d.querySelectorAll('.contact-name[data-edit-contact]')].map(b=>b.textContent),['Ana']);
  const status=d.getElementById('contacts-status');status.value='deleted';status.dispatchEvent(new dom.window.Event('change',{bubbles:true}));
  await new Promise(r=>setImmediate(r));
  d.querySelector('[data-contact-restore="c2"]').click();
  await new Promise(r=>setImmediate(r));
  assert.equal(requests.at(-1).kind,'contact.restore');
});

test('accounts filter by financial account and change categories of the selected',async()=>{
  const documents=[{id:'d1',kind:'financial',status:'open',data:{party:'Fornecedor',history:'Aluguel',bank_id:'caixa'}},{id:'d2',kind:'financial',status:'open',data:{party:'Outro',history:'Luz'}}];
  const accounts=[{id:'a1',document_id:'d1',kind:'payable',amount:'10',status:'open'},{id:'a2',document_id:'d2',kind:'payable',amount:'5',status:'open'}];
  const finance={banks:[{id:'caixa',name:'Caixa da loja',balance:'0'}],installments:[{id:'i1',account_id:'a1',kind:'payable',amount:'10',remaining:'10',paid:'0',due_date:'2026-12-10',account_status:'open'},{id:'i2',account_id:'a2',kind:'payable',amount:'5',remaining:'5',paid:'0',due_date:'2026-12-11',account_status:'open'}],payments:[],matches:[],manual_documents:documents};
  const finance_categories={categories:[{id:'k1',name:'Aluguel',kind:'expense',active:true,version:1,path:'Aluguel'}],assignments:{a1:'k1'}};
  const {dom,document:d,requests}=await setup({accounts,finance,finance_categories,events:[],documents});
  d.querySelector('[data-menu-target="accounts"][data-menu-context="payable"]').click();
  await new Promise(r=>setImmediate(r));
  assert.ok(d.body.textContent.includes('Categoria: Aluguel'));
  const bank=d.getElementById('finance-bank');assert.ok(bank);
  bank.value='caixa';bank.dispatchEvent(new dom.window.Event('change',{bubbles:true}));
  await new Promise(r=>setImmediate(r));
  assert.equal(d.querySelectorAll('[data-finance-select]').length,1);
  const pick=d.querySelector('[data-finance-select="i1"]');pick.checked=true;pick.dispatchEvent(new dom.window.Event('change',{bubbles:true}));
  await new Promise(r=>setImmediate(r));
  d.getElementById('finance-category-apply').click();
  await new Promise(r=>setImmediate(r));
  assert.deepEqual(requests.at(-1).payload,{account_ids:['a1'],category_id:'k1'});
});

test('homologation shows in the status strip and the sidebar, without a block that pushes the layout',async()=>{
  const {document:d}=await setup({homolog:{started_at:'2026-11-10T18:13:20+00:00'}});
  const env=d.getElementById('environment');
  assert.ok(env.classList.contains('homolog'));
  assert.match(env.textContent,/^HOMOLOGAÇÃO · Cópia da base real desde/);
  assert.equal(d.getElementById('foot-title').textContent,'Homologação');
  assert.equal(d.body.firstElementChild.tagName,'ASIDE');
});

test('homologation lists what the ERP would do and lets an order go to its invoice',async()=>{
  const would=[{at:'2026-11-10T18:40:00+00:00',action:'label',name:'Etiqueta de envio',target:'Shopee 261111ABC',detail:{would:'Baixaria da Shopee a etiqueta do envio 261111ABC e a imprimiria aqui.'}}];
  const {document:d}=await setup({homolog:{started_at:'2026-11-10T18:13:20+00:00'},would,orders:[ownOrder('P1','A')]});
  d.querySelector('nav [data-page=overview]').click();
  assert.match(d.body.textContent,/O que o ERP faria hoje/);
  assert.match(d.body.textContent,/Baixaria da Shopee a etiqueta do envio 261111ABC/);
  d.querySelector('nav [data-page=orders]').click();
  assert.ok(d.querySelector('[data-invoice-for="P1"]'));
  assert.equal(d.querySelector('[data-invoice-for="P1"]').disabled,false);
});

test('the overview shows each Bling store against what the ERP read, with missing numbers to copy',async()=>{
  const bling_coverage={taken_at:'2026-11-11T15:00:00+00:00',from:'2026-11-04',to:'2026-11-11',totals:{bling:3,found:1,missing:2,different:0},stores:[
    {bling_store:'205857331',channel:'shopee',store:'s1',name:'Minas',reading:'auth_denied',bling:2,found:1,missing:1,cancelled:0,equal:1,different:0,missing_list:[{number:'307686',store_number:'261106KF7AJBM6',day:'2026-11-06',total:'99.90',situation:'Em andamento'}],different_list:[]},
    {bling_store:'205925390',channel:null,store:null,name:'Temu',reading:null,bling:1,found:0,missing:1,cancelled:0,equal:0,different:0,missing_list:[],different_list:[]}]};
  const {document:d}=await setup({bling_coverage});
  d.querySelector('nav [data-page=overview]').click();
  assert.match(d.body.textContent,/Conferência com o Bling/);
  assert.match(d.body.textContent,/3 no Bling, 1 achadas, 2 faltando/);
  assert.match(d.body.textContent,/Acesso recusado/);
  assert.match(d.body.textContent,/Não lida pelo ERP/);
  assert.equal(d.querySelector('.coverage-detail [data-copy]').dataset.copy,'261106KF7AJBM6');
});

test('outside homologation the invoice button stays off and no panel appears',async()=>{
  const {document:d}=await setup({orders:[ownOrder('P1','A')]});
  d.querySelector('nav [data-page=overview]').click();
  assert.doesNotMatch(d.body.textContent,/O que o ERP faria hoje/);
  assert.equal(d.querySelector('[data-invoice-for]'),null);
});

test('homologation links the full plans list on the overview (M-162: no Sincronizar on Anúncios)',async()=>{
  const would=[{at:'2026-11-11T13:00:00+00:00',action:'stock',name:'Estoque nos anúncios',target:'Todos os anúncios',detail:{would:'Mandaria o estoque do ERP a 2 anúncios.'}}];
  const {document:d}=await setup({homolog:{started_at:'2026-11-10T18:13:20+00:00'},would});
  d.querySelector('nav [data-page=products]').click();
  // M-40: o painel da direita (com os dois Sincronizar) saiu. M-162 (29/11/2026): o Sincronizar da aba
  // Anúncios também saiu (a aba refeita não tem Vincular, Sincronizar nem Organizar).
  assert.equal(d.querySelector('[data-homolog-sync="price"]'),null);
  d.querySelector('[data-products-view=listings]').click();await new Promise(r=>setImmediate(r));await new Promise(r=>setImmediate(r));
  assert.equal(d.querySelector('[data-homolog-sync="stock"]'),null);
  d.querySelector('nav [data-page=overview]').click();
  assert.ok(d.querySelector('a[href="/api/erp-local/homolog/plans/stock.csv"]'));
});

test('outside homologation stock and price sync stay off',async()=>{
  const {document:d}=await setup({});
  d.querySelector('nav [data-page=products]').click();
  assert.equal(d.querySelector('[data-homolog-sync]'),null);
});

test('clicking an order number copies it and the customer name opens the order',async()=>{
  const {document:d}=await setup({orders:[ownOrder('P1','A')]});
  d.querySelector('nav [data-page=orders]').click();
  const number=d.querySelector('.copy-text[data-copy="P1"]');
  assert.ok(number,'número copiável');
  number.click();
  await new Promise(r=>setImmediate(r));
  assert.match(d.getElementById('notice').textContent,/Copiado: P1/);
  assert.ok(d.querySelector('[data-edit-sale]').textContent.length>0);
  assert.ok(d.querySelector('.sales-store-name .copy-text'),'número da loja copiável');
});

test('consulta: the strip says Bling owns, a change is not sent and the page says why',async()=>{
  const consulta={active:true,reason:'automático',message:'Modo consulta: o Bling manda em estoque, pedidos e cadastro até a troca. Faça a alteração no Bling.',read_posts:['/api/erp-local/price-preview','/api/erp-local/store-sales/tracking','/api/erp-local/reference-refresh','/api/erp-local/store-sales/papers/']};
  const {dom,document:d,requests}=await setup({consulta,homolog:{started_at:'2026-11-10T18:13:20+00:00'}});
  const env=d.getElementById('environment');
  assert.ok(env.classList.contains('consulta')&&!env.classList.contains('homolog'));
  assert.match(env.textContent,/^CONSULTA · O Bling manda em estoque, pedidos e cadastro até a troca/);
  assert.equal(d.getElementById('foot-title').textContent,'Consulta');
  d.querySelector('nav [data-page=products]').click();
  d.querySelector('[name=product_sku]').value='new.sku';
  d.querySelector('[name=name]').value='New product';
  d.querySelector('#product-form').dispatchEvent(new dom.window.Event('submit',{bubbles:true,cancelable:true}));
  await new Promise(r=>setImmediate(r));await new Promise(r=>setImmediate(r));
  assert.equal(requests.length,0);
  assert.match(d.getElementById('notice').textContent,/^Modo consulta: o Bling manda/);
  assert.ok(d.getElementById('notice').classList.contains('error'));
  assert.equal(dom.window.erpConsultaRefuses('POST','/api/erp-local/price-preview'),false);
  assert.equal(dom.window.erpConsultaRefuses('POST','/api/erp-local/store-sales/papers/sheet'),false);
  assert.equal(dom.window.erpConsultaRefuses('POST','/api/erp-local/store-sales/labels'),true);
  assert.equal(dom.window.erpConsultaRefuses('POST','/erp/api/erp-local/commands'),true);
  assert.equal(dom.window.erpConsultaRefuses('GET','/api/erp-local/state'),false);
});

test('consulta: the product editor only shows, with no save button and nothing sent',async()=>{
  const p={sku:'dg053.sp',name:'A17',kind:'simple',components:[],balances:[],price:'10',cost_price:'5',details:{version:1,unit:'UN',status:'active'}};
  const {dom,document:d,requests}=await setup({products:[p],consulta:{active:true,reason:'automático',message:'Modo consulta: o Bling manda.',read_posts:[]}});
  dom.window.HTMLElement.prototype.scrollIntoView=()=>{};
  d.querySelector('nav [data-page=products]').click();
  d.querySelector('[data-edit-product]').click();
  const form=d.querySelector('#product-edit-form');
  assert.ok(form.classList.contains('read-only'));
  const buttons=[...form.querySelectorAll('button')].map(b=>b.textContent.trim());
  assert.ok(!buttons.some(t=>/Salvar/.test(t)),buttons.join(','));
  // M-121 (28/11/2026): sem a frase "Somente consulta…" e sem a faixa; o Fechar foi para o canto superior
  // direito da página (a linha do nome do produto). O modo Consulta continua: campos travados, nada enviado.
  assert.doesNotMatch(form.textContent,/Somente consulta/);assert.equal(form.querySelector('.form-footer'),null);
  assert.equal(d.querySelector('header .header-actions #product-edit-cancel').textContent,'Fechar');
  // M-110: o painel da direita saiu do cadastro.
  assert.equal(d.getElementById('action-rail').innerHTML,'');
  assert.equal(form.querySelector('#product-rename-open'),null);
  const before=requests.length;
  form.dispatchEvent(new dom.window.Event('submit',{bubbles:true,cancelable:true}));
  await new Promise(r=>setImmediate(r));await new Promise(r=>setImmediate(r));
  assert.equal(requests.length,before);
  d.querySelector('#product-edit-cancel').click();
  assert.equal(d.querySelector('#product-edit-form'),null);
});

test('the product code is changed from the editor, as in Bling, and the editor follows it',async()=>{
  const p={sku:'dg053.sp',name:'A17',kind:'simple',components:[],balances:[],price:'10',cost_price:'5',details:{version:1,unit:'UN',status:'active'}};
  const {dom,document:d,requests}=await setup({products:[p],consulta:{active:false,read_posts:[]}});
  dom.window.HTMLElement.prototype.scrollIntoView=()=>{};
  d.querySelector('nav [data-page=products]').click();
  d.querySelector('[data-edit-product]').click();
  d.querySelector('#product-rename-open').click();
  const dialog=d.getElementById('product-rename-dialog');
  assert.match(dialog.textContent,/Pedidos já registrados mantêm o código da venda/);
  dialog.querySelector('[data-rename-confirm]').click();
  assert.equal(requests.length,0);
  dialog.querySelector('[name=product_rename_to]').value=' dg053.novo ';
  dialog.querySelector('[data-rename-confirm]').click();
  await new Promise(r=>setImmediate(r));await new Promise(r=>setImmediate(r));
  const sent=requests.find(r=>r.kind==='product.rename');
  assert.deepEqual(sent.payload,{from:'dg053.sp',to:'dg053.novo'});
  assert.equal(d.getElementById('product-rename-dialog'),null);
});

// 02/12/2026 (dono): Produtos liberado para alteração com o Bling ainda sendo lido. O servidor diz quais
// comandos passam no modo Consulta (state.consulta.commands); a tela deixa de travar o cadastro e só
// segura o que ainda é do Bling (trocar código, estoque, pedidos).
test('consulta with the product register released: the strip says so, the editor saves, a new product is sent and the rest stays refused',async()=>{
  const commands=['product.create','product.update','product.delete','product.restore','product.clone','product.batch','product.price_adjust','category.save','category.assign','price_list.save'];
  const consulta={active:true,reason:'automático',message:'Modo consulta: o Bling manda em estoque e pedidos até a troca. Faça a alteração no Bling.',read_posts:[],writes:[],commands};
  const {dom,document:d,requests}=await setup({products:[z0400()],consulta});
  dom.window.HTMLElement.prototype.scrollIntoView=()=>{};
  const env=d.getElementById('environment');
  assert.ok(env.classList.contains('consulta'));
  assert.match(env.textContent,/^CONSULTA · O Bling manda em estoque e pedidos até a troca · O cadastro de produtos já se altera aqui/);
  assert.doesNotMatch(env.textContent,/Aqui só se consulta/);
  const refuses=(kind)=>dom.window.erpConsultaRefuses('POST','/erp/api/erp-local/commands',kind===undefined?undefined:JSON.stringify({operation_key:'k',kind,payload:{}}));
  for(const kind of commands)assert.equal(refuses(kind),false,kind);
  for(const kind of ['product.rename','stock.post','depot.create','order.save',''])assert.equal(refuses(kind),true,kind);
  assert.equal(refuses(undefined),true);
  assert.equal(dom.window.erpConsultaRefuses('POST','/api/erp-local/store-sales/labels'),true);
  d.querySelector('nav [data-page=products]').click();d.querySelector('[data-edit-product="z0400"]').click();
  const form=d.querySelector('#product-edit-form');
  assert.ok(!form.classList.contains('read-only'));
  assert.equal(form.querySelector('.form-footer'),null);assert.equal(d.querySelector('header #product-edit-cancel').textContent,'Fechar');
  // O código continua sendo trocado no Bling até a troca.
  assert.equal(form.querySelector('#product-rename-open'),null);
  form.querySelector('[name=name]').value='Nome daqui';
  fecharCadastro(d);await ticks();
  assert.deepEqual(requests.map(r=>r.kind),['product.update']);
  assert.equal(requests[0].payload.data.name,'Nome daqui');
  assert.doesNotMatch(d.getElementById('notice').textContent,/consulta/i);
});

test('consulta: Objetos de postagem shows Bling\'s own objects, as Bling lists them, and the menu shows it',async()=>{
  const {dom,document:d}=await setup({consulta:{active:true,reason:'automático',message:'Modo consulta.',read_posts:[]}});
  const plain=dom.window.fetch,asked=[];
  dom.window.fetch=async (url,options)=>{if(String(url).includes('/bling-objects')){asked.push(String(url));return {ok:true,status:200,json:async()=>({items:[{object:'1',number:'307578',store_number:'2000015884543969',remessa:'',client:'Cliente Teste (apelido1)',service:'Expresso (511948)',tracking:'AE117561356BR',situation:'Entregue',description:'Chegou',departure:'2026-11-05',logistics:'ML - 33'}],total:1,offset:0,logistics:[{id:'583444',name:'ML - 33',objects:1}],copy:{taken_at:'2026-11-23T15:00:00+00:00',orders_missing:0},own_tracking:{ml:{bling:1,same:1,different:0,unread:0}}})};}return plain(url,options);};
  const nav=d.querySelector('nav [data-page=logistics]');
  assert.ok(nav&&!nav.classList.contains('extra'));
  nav.click();
  await new Promise(r=>setTimeout(r,10));
  const main=d.querySelector('main').textContent;
  for(const text of ['Objetos de postagem','307578','Cliente Teste (apelido1)','Expresso (511948)','AE117561356BR','Entregue','ML - 33 (1)'])assert.ok(main.includes(text),text);
  assert.doesNotMatch(main,/Envios próprios/);
  assert.match(asked[0],/from=\d{4}-\d{2}-\d{2}&to=\d{4}-\d{2}-\d{2}/);
  const rail=d.querySelector('.rail-info').textContent;
  assert.match(rail,/Quantidade de objeto\s*1/);assert.match(rail,/1 de 1/);
  const item=[...d.querySelectorAll('[data-menu-target="logistics"]')].find(b=>/Objetos de postagem/.test(b.textContent));
  assert.ok(item&&!item.classList.contains('extra'));
});

test('inside DaVinci (embed=1) only the screen shows, and #orders/store opens the sales read from the stores',async()=>{
  const consulta={active:true,reason:'automático',message:'Modo consulta.',read_posts:[]};
  const {document:d}=await setup({consulta},'http://127.0.0.1:8765/erp?embed=1#products');
  assert.ok(d.body.classList.contains('embedded'));
  assert.equal(d.getElementById('abertura'),null);
  assert.doesNotMatch(d.getElementById('title').textContent,/Controle da operação/);
  assert.equal(d.querySelector('nav [data-page=products].active')?.dataset.page||d.getElementById('title').textContent.includes('Produto')?'products':'',  'products');
  const plain=await setup({consulta},'http://127.0.0.1:8765/erp#products');
  assert.ok(!plain.document.body.classList.contains('embedded'));
  assert.ok(plain.document.getElementById('abertura'));
  const orders=await setup({consulta},'http://127.0.0.1:8765/erp?embed=1#orders/store');
  // M-176 (29/11/2026): a lista das contas, sem as abas (Pedidos próprios sai da tela) e com a barra nova.
  assert.equal(orders.document.body.dataset.ordersView,'store');
  assert.ok(orders.document.querySelector('main #pv-bar'));
  assert.doesNotMatch(orders.document.querySelector('main').textContent,/Lidos das contas|Pedidos próprios/);
  const css=fs.readFileSync(path.join(assets,'bling-layout.css'),'utf8');
  assert.match(css,/body\.embedded \.sidebar,body\.embedded \.erp-topbar/);
});

test('M-28: Produtos 2 (embed) marks the screen from the first paint; Pedidos 2 (embed) hides the banner too since M-176',async()=>{
  const consulta={active:true,reason:'automático',message:'Modo consulta.',read_posts:[]};
  // Antes do primeiro desenho (sem o state ainda), para a faixa não piscar.
  const dom=new JSDOM(fs.readFileSync(path.join(assets,'index.html'),'utf8'),{url:'http://127.0.0.1:8765/erp?embed=1#products',runScripts:'outside-only'});activeDOMs.add(dom);
  dom.window.fetch=()=>new Promise(()=>{});
  dom.window.eval(['nivel.js','consulta.js','chrome.js','operations.js','fulfillment.js','product-number.js','catalog.js','integrations.js','contacts.js','returns.js','deposits.js','sellers.js','inventory.js','product-characteristics.js','product-details.js','product-title.js','product-list.js','listings-tab.js','produto-anuncio.js','xlsx.js','product-stock.js','price-lists.js','categories.js','production.js','payment-methods.js','cash-register.js','pos.js','proposals.js','sales-form.js','access.js','inbound.js','tax-guides.js','companies.js','store-sales.js','pedidos2.js','pedidos2-paineis.js','app.js','navigation.js'].filter(f=>fs.existsSync(path.join(assets,f))).map(f=>fs.readFileSync(path.join(assets,f),'utf8')).join('\n'));
  assert.equal(dom.window.document.body.dataset.screen,'products');
  const {document:d}=await setup({consulta},'http://127.0.0.1:8765/erp?embed=1#products');
  assert.equal(d.body.dataset.screen,'products');assert.ok(d.body.classList.contains('embedded'));
  assert.match(d.getElementById('environment').textContent,/CONSULTA/,'o texto continua lá; só o CSS desta tela esconde');
  const orders=await setup({consulta},'http://127.0.0.1:8765/erp?embed=1#orders');
  assert.equal(orders.document.body.dataset.screen,'orders');
  const css=fs.readFileSync(path.join(assets,'bling-layout.css'),'utf8');
  const only=[...css.matchAll(/^body\.embedded\[data-screen=products\][^{]*\{/gm)].map(m=>m[0]);
  assert.equal(only.length,7,'as regras do M-28 valem só para Produtos embutido');
  assert.doesNotMatch(css,/body\.embedded #environment|body\.embedded #header-context/);
  // M-176 (29/11/2026): o Pedidos 2 embutido também sem a faixa (só ele: fora do DaVinci ela fica).
  assert.match(css,/body\.embedded\[data-screen=orders\] #environment/);
});

test('stock entries: one row per order with the red V and the number, at the moment it left, reservations out, and the number opens the order',async()=>{
  const lines=dom=>dom.window.eval('stockLines')([
    {created_at:'2026-11-24T18:34:00Z',physical_delta:'-1.000',reserved_delta:'-1.000',reason:'Espelho do Bling',orders:[{number:'310288',quantity:'1',shipped_at:'2026-11-24T18:32:22+00:00'}]},
    {created_at:'2026-11-24T18:33:00Z',physical_delta:'-1.000',reserved_delta:'0',reason:'Espelho do Bling',orders:[]},
    {created_at:'2026-11-24T17:26:00Z',physical_delta:'0',reserved_delta:'1',reason:'Espelho do Bling',orders:[]},
    {created_at:'2026-11-24T14:38:00Z',physical_delta:'-2.000',reserved_delta:'-2.000',reason:'Espelho do Bling',orders:[{number:'310306',quantity:'1',shipped_at:'2026-11-24T14:32:00+00:00'},{number:'310181',quantity:'1',shipped_at:'2026-11-24T14:32:00+00:00'}]},
    {created_at:'2026-11-24T14:32:00Z',physical_delta:'-1.000',reserved_delta:'-1.000',reason:'Espelho do Bling',orders:[]},
  ]);
  const {dom,document:d}=await setup({});
  // 310288 shows when it left (15:32, as Bling), not when the copy saw the balance (15:34).
  assert.deepEqual(JSON.parse(JSON.stringify(lines(dom).map(l=>[l.physical_delta,l.order,l.created_at]))),[
    ['-1','','2026-11-24T18:33:00Z'],
    ['-1','310288','2026-11-24T18:32:22+00:00'],
    ['-1','310306','2026-11-24T14:32:00+00:00'],
    ['-1','310181','2026-11-24T14:32:00+00:00'],
    ['-1','','2026-11-24T14:32:00Z'],
  ]);
  const link=d.createElement('div');link.innerHTML=dom.window.eval('orderLink')('310306');d.body.append(link);
  const button=link.querySelector('[data-open-order]');
  assert.equal(button.querySelector('.v-badge').textContent,'V','o V vermelho do Bling');
  assert.equal(button.lastChild.textContent,'310306');
  assert.equal(button.getAttribute('aria-label'),'Pedido de venda 310306');
  const asked=[];const plain=dom.window.fetch;
  dom.window.fetch=async (url,options)=>{asked.push(String(url));if(String(url).includes('/store-sales/detail'))return {ok:true,status:200,json:async()=>({number:'2611244DTPPCJT',bling_number:'310306'})};if(String(url).includes('/store-sales?'))return {ok:true,status:200,json:async()=>({items:[{number:'2611244DTPPCJT',channel:'shopee',store_id:'s1',bling_number:'310306'}],total:1,offset:0})};return plain(url,options);};
  link.querySelector('[data-open-order]').click();
  await new Promise(r=>setTimeout(r,20));
  assert.ok(asked.some(u=>u.includes('/store-sales?q=310306')),asked.join(' '));
  assert.ok(asked.some(u=>u.includes('/store-sales/detail?channel=shopee&store=s1&number=2611244DTPPCJT')));
  assert.equal(d.querySelector('nav [data-page].active')?.dataset.page,'orders');
});

test('outside consulta a change is sent as before',async()=>{
  const {dom,document:d,requests}=await setup({consulta:{active:false,read_posts:[]}});
  assert.ok(!d.getElementById('environment').classList.contains('consulta'));
  d.querySelector('nav [data-page=products]').click();
  d.querySelector('[name=product_sku]').value='new.sku';
  d.querySelector('[name=name]').value='New product';
  d.querySelector('#product-form').dispatchEvent(new dom.window.Event('submit',{bubbles:true,cancelable:true}));
  await new Promise(r=>setImmediate(r));
  assert.equal(requests[0].kind,'product.create');
});

test('a store opened in Integrations asks only for its own orders, which are no longer in the page state',async()=>{
 const policy={channel:'tiktok',store:'TT1',status:'shadow',data:{name:'TikTok local',credentials_present:true,cancellation:'review'}};
 const native={accounts:[{integration_id:'TT1',platform:'tiktok',state:'read_ok',has_more:false,pages_read:1,identity_match:true}],orders:[{channel:'tiktok',store:'TT1',local_items:[{line_id:'11',state:'matched',sku:'demo.kit',kind:'kit'}],data:{id:'7000000000000000009',status:'AWAITING_SHIPMENT',within_window:true,items:[{line_id:'11',quantity:1,seller_sku:'demo.kit',sale_price:{amount:'15.00',currency:'BRL'}}]}}]};
 const {dom,document:d}=await setup({integration_registry:{policies:[policy],unbound_profiles:[],observed_profiles:1}});dom.window.HTMLElement.prototype.scrollIntoView=()=>{};
 const asked=[],before=dom.window.fetch;
 dom.window.fetch=async(url,options)=>{if(String(url).startsWith('/api/erp-local/native-orders?')){asked.push(String(url));return {ok:true,status:200,json:async()=>native};}return before(url,options);};
 d.querySelector('nav [data-page=integrations]').click();d.querySelector('[data-policy-select]').click();
 assert.match(d.querySelector('main').textContent,/Carregando os pedidos lidos desta conta/);
 for(let i=0;i<5;i++)await new Promise(r=>setImmediate(r));
 assert.deepEqual(asked,['/api/erp-local/native-orders?channel=tiktok&store=TT1']);
 assert.match(d.querySelector('main').textContent,/7000000000000000009/);
});

test('the DaVinci opening covers the page while it loads and leaves once the state is in',async()=>{
 const {document:d}=await setup();
 const opening=d.getElementById('abertura');
 assert.ok(opening&&opening.querySelector('.ab-v')&&/DaVinci\s*ERP/.test(opening.textContent));
 await new Promise(r=>setTimeout(r,1400));
 assert.ok(opening.classList.contains('pronta'));
});

test('behind the gate (/erp) the video and the store logos come from /erp/assets',async()=>{
 const {document:d,dom}=await setup({},'http://127.0.0.1:8765/erp');
 assert.equal(d.querySelector('.guide-video video').getAttribute('src'),'/erp/assets/como-usar.mp4');
 assert.equal(d.querySelector('.guide-video track').getAttribute('src'),'/erp/assets/como-usar.vtt');
 assert.match(dom.window.storeMark('ml'),/href="\/erp\/assets\/logos\/mercado-livre\.png"/);
 const {document:local}=await setup();
 assert.equal(local.querySelector('.guide-video video').getAttribute('src'),'/assets/como-usar.mp4');
});

test('Atualizar on the store sales list fetches the list again, keeping the old one meanwhile',async()=>{
 const {dom,document:d}=await setup();
 const asked=[],before=dom.window.fetch;
 // M-176: a lista é o POST /store-sales/lista; o Atualizar da barra é o mesmo do canto.
 dom.window.fetch=async(url,options)=>{if(String(url)==='/api/erp-local/store-sales/lista'){asked.push(String(url));return {ok:true,status:200,json:async()=>({items:[{number:'A1',channel:'ml',store_id:'c1',store:'ML',created_at:'2026-11-09',total:'1.00',bling_number:'9'}],total:1,offset:0})};}return before(url,options);};
 d.querySelector('nav [data-page=orders]').click();d.querySelector('[data-sales-view=store]').click();
 for(let i=0;i<4;i++)await new Promise(r=>setImmediate(r));
 assert.equal(asked.length,1);
 d.getElementById('refresh').click();
 assert.ok(d.querySelector('[data-pv-row]'),'a lista de antes fica enquanto a nova não chega');
 for(let i=0;i<6;i++)await new Promise(r=>setImmediate(r));
 assert.equal(asked.length,2);
 d.querySelector('[data-pv-refresh]').click();
 for(let i=0;i<6;i++)await new Promise(r=>setImmediate(r));
 assert.equal(asked.length,3);
});

test('Voltar and the browser back return one step: page, tab and opened record, not the start',async()=>{
 const {dom,document:d}=await setup();
 const back=d.getElementById('back'),active=()=>d.querySelector('nav [data-page].active').dataset.page;
 const listings=()=>!!d.querySelector('[data-products-view=listings].active,[data-products-view=listings][aria-selected=true]')||/Carregando os anúncios|Os anúncios das lojas/.test(d.getElementById('content').textContent);
 assert.ok(back.disabled);
 d.querySelector('nav [data-page=products]').click();
 assert.ok(!back.disabled);
 d.querySelector('[data-products-view=listings]').click();
 assert.ok(listings());
 const popped=()=>new Promise(r=>dom.window.addEventListener('popstate',()=>setTimeout(r,0),{once:true}));
 let wait=popped();back.click();await wait;
 assert.equal(active(),'products');assert.ok(!listings());
 wait=popped();dom.window.history.back();await wait;
 assert.equal(active(),'inicio');
 assert.ok(back.disabled);
 assert.equal(dom.window.location.hash,'#inicio');
});

test('F5 on a page reopens that page',async()=>{
 const {document:d}=await setup({},'http://127.0.0.1:8765/#stock');
 assert.equal(d.querySelector('nav [data-page].active').dataset.page,'stock');
});

test('consulta: menus keep only what the tasks asked for, the rest stays reachable',async()=>{
  const consulta={active:true,reason:'automático',message:'Modo consulta.',read_posts:[]};
  const {dom,document:d}=await setup({consulta});
  assert.ok(d.body.classList.contains('consulta'));
  const shown=[...d.querySelectorAll('nav [data-page]')].filter(b=>!b.classList.contains('extra')).map(b=>b.dataset.page);
  assert.deepEqual(shown,['inicio','overview','products','stock','orders','logistics','accounts','integrations','history']);
  const menu=[...d.querySelectorAll('.top-menu-popover [data-menu-target]')].filter(b=>!b.classList.contains('extra')).map(b=>b.dataset.menuTarget+'|'+b.dataset.menuContext);
  assert.deepEqual(menu.sort(),['accounts|payable','logistics|objects','orders|','products|','stock|']);
  assert.equal([...d.querySelectorAll('.top-menu-popover h3')].filter(h=>!h.classList.contains('extra')).length>0,true);
  d.querySelector('nav [data-page=overview]').click();
  assert.doesNotMatch(d.querySelector('main').textContent,/cenário local|Teste a disputa/);
  d.querySelector('nav [data-page=parity]').click();
  assert.ok(d.querySelector('main').textContent.length>0);
  dom.window.close();
});

test('consulta: Financeiro lists the bills copied from Bling, with search and the overdue filter',async()=>{
  const consulta={active:true,reason:'automático',message:'Modo consulta.',read_posts:[]};
  const {dom,document:d}=await setup({consulta});
  const fetcher=dom.window.fetch;
  const row=(id,supplier,due,overdue)=>({id,supplier,history:'Conta '+id,document:'D'+id,due_date:due,competence:'',amount:100,balance:100,situation:'Em aberto',category_id:null,payments:0,repeats:false,overdue,detailed:true});
  const copy={taken_at:'2026-11-23T12:00:00+00:00',totals:{count:2,amount:200,balance:200,overdue:1},rows:[row('1','Fornecedor A','2026-11-01',true),row('2','Fornecedor B','2026-12-01',false)]};
  dom.window.fetch=async(url,options)=>url==='/api/erp-local/bling-payables'?{ok:true,status:200,json:async()=>copy}:fetcher(url,options);
  d.querySelector('nav [data-page=accounts]').click();
  for(let i=0;i<6;i++)await new Promise(r=>setImmediate(r));
  const main=d.querySelector('main');
  assert.match(main.textContent,/Contas a pagar do Bling/);
  assert.equal(d.querySelector('header h1').textContent,'Contas a pagar');
  assert.equal(main.querySelectorAll('[data-payable-row]').length,2);
  assert.equal(d.querySelector('#entry-form'),null);
  assert.equal(d.querySelectorAll('main .creation-panel').length,0);
  // Opens on the quarter, like Bling; cleared here so the rows of any date show.
  assert.match(d.getElementById('payables-from').value,/^\d{4}-\d{2}-01$/);
  for(const id of ['payables-from','payables-to']){const f=d.getElementById(id);f.value='';f.dispatchEvent(new dom.window.Event('change',{bubbles:true}));}
  assert.match(d.getElementById('payables-count').textContent,/2 de 2 contas · R\$\s?200,00 no total · R\$\s?200,00 a pagar/);
  const due=d.getElementById('payables-due');due.value='1';due.dispatchEvent(new dom.window.Event('change',{bubbles:true}));
  assert.deepEqual([...d.querySelectorAll('[data-payable-row]')].filter(r=>!r.hidden).map(r=>r.children[1].textContent),['Fornecedor A']);
  dom.window.close();
});

test('consulta: Integrações says store by store whether the ERP has every sale Bling has',async()=>{
  const consulta={active:true,reason:'automático',message:'Modo consulta.',read_posts:[]};
  const bling_coverage={taken_at:'2026-11-23T10:00:00+00:00',from:'2026-11-17',to:'2026-11-23',totals:{},stores:[
    {bling_store:'1',channel:'shopee',store:'s1',name:'Mega',reading:'complete',bling:10,cancelled:0,found:10,missing:0,equal:9,different:1,missing_list:[],different_list:[]},
    {bling_store:'2',channel:null,store:null,name:'conta sem cadastro no DaVinci',reading:null,bling:3,cancelled:0,found:0,missing:3,equal:0,different:0,missing_list:[],different_list:[]}]};
  const {dom,document:d}=await setup({consulta,bling_coverage});
  d.querySelector('nav [data-page=integrations]').click();
  const text=d.querySelector('main').textContent;
  assert.match(text,/Contas: igual ao Bling\?/);assert.match(text,/Igual ao Bling/);assert.match(text,/Não lida pelo ERP/);assert.match(text,/1 de 1 contas lidas/);
  assert.equal(d.querySelectorAll('.integration-card').length,0);
  dom.window.close();
});

test('a light product from the screen state opens in the editor after asking for the whole product',async()=>{
  const light={sku:'dg053.sp',name:'A17',kind:'simple',components:[],balances:[],price:'10',cost_price:'5',light:true,details:{version:1,status:'active',gtin:'7908855913168'}};
  const full={...light,light:undefined,details:{version:1,unit:'UN',status:'active',gtin:'7908855913168',gtin_tax:'',voltage:'bivolt'},price_table:null};
  delete full.light;
  const {dom,document:d}=await setup({products:[light]});
  const fetcher=dom.window.fetch,asked=[];
  dom.window.fetch=async(url,options)=>{asked.push(url);return url==='/api/erp-local/products/dg053.sp/full'?{ok:true,status:200,json:async()=>full}:fetcher(url,options);};
  dom.window.HTMLElement.prototype.scrollIntoView=()=>{};
  d.querySelector('nav [data-page=products]').click();
  d.querySelector('[data-edit-product]').click();
  assert.match(d.querySelector('main').textContent,/Abrindo dg053\.sp/);
  for(let i=0;i<6;i++)await new Promise(r=>setImmediate(r));
  assert.deepEqual(asked.filter(u=>u.includes('/full')),['/api/erp-local/products/dg053.sp/full']);
  assert.equal(d.querySelector('#product-edit-form [name=name]').value,'A17');
  assert.equal(d.querySelector('#product-edit-form [name=voltage]'),null);
  dom.window.close();
});

// 02/12/2026 (produção, primeiro dia do cadastro liberado): o segundo salvamento do mesmo produto dentro
// de um minuto era recusado com "O produto mudou", porque a tela repunha a cópia guardada do produto
// inteiro, com a versão de antes do primeiro salvamento.
test('saving the same product twice in a row sends the new version: the kept whole product is dropped after a command',async()=>{
  let server=0;
  const light=()=>({sku:'dg053.sp',name:'A17',kind:'simple',components:[],balances:[],price:'10',cost_price:'5',light:true,details:{version:server,status:'active'}});
  const full=()=>({sku:'dg053.sp',name:'A17',kind:'simple',components:[],balances:[],price:'10',cost_price:'5',details:{version:server,unit:'UN',status:'active'},price_table:null});
  const {dom,document:d}=await setup({products:[light()]});
  const fetcher=dom.window.fetch,asked=[],sent=[];
  dom.window.fetch=async(url,options)=>{
    if(url==='/api/erp-local/products/dg053.sp/full'){asked.push(server);return {ok:true,status:200,json:async()=>full()};}
    if(url==='/api/erp-local/commands'){
      const body=JSON.parse(options.body);sent.push([body.kind,body.payload.version]);
      if(body.payload.version!==server)return {ok:false,status:409,json:async()=>({code:'product_conflict',message:'O produto mudou. Atualize antes de salvar.'})};
      server++;return {ok:true,status:200,json:async()=>({sku:'dg053.sp',version:server,replayed:false})};
    }
    if(url==='/api/erp-local/state'){const s=await (await fetcher(url,options)).json();return {ok:true,status:200,json:async()=>({...s,products:[light()]})};}
    return fetcher(url,options);
  };
  dom.window.HTMLElement.prototype.scrollIntoView=()=>{};
  const wait=async()=>{for(let i=0;i<12;i++)await new Promise(r=>setImmediate(r));};
  const save=async()=>{fecharCadastro(d);await wait();},open=async()=>{d.querySelector('[data-edit-product]').click();await wait();d.querySelector('#product-edit-form [name=name]').value='Outro nome';};
  d.querySelector('nav [data-page=products]').click();await open();
  await save();
  assert.equal(avisoM362(d),'Alterações salvas.');
  await open();await save();
  assert.deepEqual(sent,[['product.update',0],['product.update',1]]);
  // Depois de cada comando o produto inteiro é relido ao abrir, já com a versão nova.
  await open();assert.deepEqual(asked,[0,1,2]);
  // Outra pessoa salvou no meio: o salvamento é recusado, a tela relê na hora o produto de agora (M-362: o
  // digitado fica) e o salvamento seguinte já vale.
  server=5;await save();
  assert.equal(avisoM362(d),'O produto mudou. Confira e clique em Fechar de novo. Nada foi salvo.');
  assert.deepEqual(asked,[0,1,2,5]);assert.equal(d.querySelector('#product-edit-form [name=name]').value,'Outro nome');
  await save();
  assert.deepEqual(sent.slice(2),[['product.update',2],['product.update',5]]);
  assert.equal(server,6);
  assert.equal(avisoM362(d),'Alterações salvas.');
  dom.window.close();
});

test('an integration card shows the week of sales the ERP read against Bling',async()=>{
  const p={channel:'amazon',store:'s-amz',status:'shadow',data:{name:'poofy',platform:'amazon',credentials_present:true,authorization_read:{state:'identity_review',current:false,checked_at:'2026-11-05T10:00:00+00:00'}}};
  const bling_coverage={from:'2026-11-17',to:'2026-11-23',stores:[{bling_store:'9',channel:'amazon',store:'s-amz',name:'poofy',bling:43,found:43,missing:0,equal:43,different:0}]};
  const {dom,document:d}=await setup({integration_registry:{policies:[p],unbound_profiles:[],observed_profiles:68},bling_coverage});
  d.querySelector('nav [data-page=integrations]').click();
  const card=d.querySelector('.integration-card');
  assert.match(card.textContent,/43 de 43 vendas iguais ao Bling/);
  assert.match(card.textContent,/Vínculo identificado/);
  dom.window.close();
});

test('outside consulta the Financeiro offers the one-time import of the Bling bills',async()=>{
  const {dom,document:d}=await setup({});
  const fetcher=dom.window.fetch,posted=[];
  const row={id:'1',supplier:'Fornecedor A',history:'Conta 1',document:'D1',due_date:'2026-12-01',competence:'',amount:100,balance:100,situation:'Em aberto',category_id:null,payments:0,repeats:false,overdue:false,detailed:true};
  const copy={taken_at:'2026-11-23T12:00:00+00:00',totals:{count:1,amount:100,balance:100,balance_unknown:0,overdue:0},rows:[row],import:{bills:1,waiting:0,amount:100,paid_before:0,to_pay:100,stock_lots:0,unknown_supplier:0,categories:{},imported:null}};
  dom.window.confirm=()=>true;
  dom.window.fetch=async(url,options)=>{
    if(url==='/api/erp-local/bling-payables/import'){posted.push(options?.method);return {ok:true,status:200,json:async()=>({bills:1,created:1,payments_before_switch:0})};}
    if(url==='/api/erp-local/bling-payables')return {ok:true,status:200,json:async()=>copy};
    return fetcher(url,options);
  };
  d.querySelector('nav [data-page=accounts]').click();
  for(let i=0;i<6;i++)await new Promise(r=>setImmediate(r));
  assert.match(d.querySelector('main').textContent,/Na troca: 1 contas viram do ERP/);
  d.querySelector('#bling-payables-import').click();
  for(let i=0;i<6;i++)await new Promise(r=>setImmediate(r));
  assert.deepEqual(posted,['POST']);
  dom.window.close();
});

// 03/12/2026 — Estoque sem a ponte do Bling (pedido do dono: "qualquer alteração… em Estoque fica só aqui
// e não se aplica ao Bling"; "nenhuma leitura"). Com state.consulta.stock_bridge === false as janelas
// chamam as rotas gêmeas do ERP (estoque_proprio.py), com a lista de tags e o cabeçalho do ERP, e nunca
// as do DaVinci (que gravam no Bling). Com a ponte ligada tudo segue como nos testes acima.
const semPonte=writes=>({active:true,stock_bridge:false,reason:'automático',message:'Modo consulta',read_posts:[],writes,commands:[]});
test('03/12: with the Estoque bridge cut the Saída goes to the ERP route (tags, ERP header, the window key) and never to DaVinci; the available is read from the ERP',async()=>{
 const c=await m300Page({consulta:semPonte(['/api/erp-local/estoque/saidas']),routes:{
  '/api/erp-local/estoque/saidas':m300Ok('S4'),
  '/api/erp-local/estoque/disponivel':()=>({body:{sku:'mala.sucata',fisico:54,reservado:0,disponivel:54,lido_em:'2026-12-03T13:00:00+00:00'}}),
 }});
 const called=path=>c.calls.filter(x=>x.path===path);
 await c.open('mala.sucata');
 await c.send('saida',54,'sucata vendida');
 assert.equal(c.notice(),'Saída lançada.');
 const sent=called('/api/erp-local/estoque/saidas');
 assert.equal(sent.length,1);
 assert.equal(sent[0].headers['X-ERP-Local'],'1');
 assert.match(sent[0].headers['Idempotency-Key'],/^[0-9a-f-]{36}$/);
 const {tags,...rest}=sent[0].body;
 assert.deepEqual(rest,{sku:'mala.sucata',quantidade:54,observacao:'sucata vendida'});
 assert.ok(Array.isArray(tags),'a lista de tags vai junto');
 assert.deepEqual(c.calls.filter(x=>x.path.startsWith('/api/estoque/')).map(x=>x.path),[],'nada vai ao DaVinci (que grava no Bling)');
 assert.ok(called('/api/erp-local/estoque/disponivel').length>=1,'o disponível da janela é o do ERP');
 assert.equal(c.cell('mala.sucata'),'0');
});
test('03/12: with the bridge cut the tag change and the copy ask the ERP routes; the texts no longer say the code changes in Bling or takes an hour',async()=>{
 const asked=[];
 const reply=path=>body=>{asked.push([path,body]);return {body:path.endsWith('/trocar-tag/previa')?{itens:[{sku:'dg019.ra',novo:'dg019.sp',acao:'alterar',motivo:null}],alterar:1,pular:0}:{itens:[{sku:'dg019.ra',novo:'dg019.sp',estado:'ok',motivo:null,situacao:'ok'}],ok:1,pulado:0,falhou:0}};};
 const routes={};for(const p of ['/api/erp-local/estoque/trocar-tag/previa','/api/erp-local/estoque/trocar-tag'])routes[p]=reply(p);
 const ctx=await p2Page({consulta:semPonte(Object.keys(routes)),routes});
 const {dom,document:d,calls}=ctx;
 const done=dom.window.eval("bulkTag(['dg019.ra'],'.sp')");await tick(8);
 const dialog=d.getElementById('p2-tag-dialog');assert.ok(dialog);
 assert.deepEqual(asked.map(a=>a[0]),['/api/erp-local/estoque/trocar-tag/previa']);
 assert.deepEqual([asked[0][1].skus,asked[0][1].tag,Array.isArray(asked[0][1].tags)],[['dg019.ra'],'.sp',true]);
 dialog.querySelector('[data-tag-confirm]').click();await tick(8);
 assert.deepEqual(asked.map(a=>a[0]),['/api/erp-local/estoque/trocar-tag/previa','/api/erp-local/estoque/trocar-tag']);
 assert.match(dialog.querySelector('.p2-tag-warning').textContent,/já mudaram aqui, no Estoque\. No Bling e no DaVinci nada muda\./);
 assert.doesNotMatch(dialog.textContent,/1 hora/);
 assert.deepEqual(calls.filter(x=>x.path.startsWith('/api/produtos')).map(x=>x.path),[],'nenhuma rota do DaVinci');
 dialog.querySelector('[data-tag-close]').click();await done;
 assert.equal(dom.window.eval('p2CopyPrazo(0)'),'agora');
 assert.equal(dom.window.eval('p2CopyPrazo(15)'),'em até 15 minutos');
 assert.equal(dom.window.eval('p2DicaBling()'),'Obrigatório.');
 assert.equal(dom.window.eval('transferDone()'),'Transferência lançada.');
});
test('03/12: with the bridge on (no mark from the server) the same windows still call DaVinci',async()=>{
 const ctx=await p2Page({routes:{'/api/produtos/trocar-tag/previa':()=>({body:{itens:[{sku:'dg019.ra',novo:null,acao:'pular',motivo:'já tem a tag'}],alterar:0,pular:1}})}});
 const {dom,document:d,calls}=ctx;
 dom.window.eval("bulkTag(['dg019.ra'],'.ra')");await tick(8);
 assert.ok(d.getElementById('p2-tag-dialog'));
 const sent=calls.filter(x=>x.path==='/api/produtos/trocar-tag/previa');
 assert.equal(sent.length,1);assert.deepEqual(sent[0].body,{skus:['dg019.ra'],tag:'.ra'});assert.equal(sent[0].headers['X-ERP-Local'],undefined);
 assert.deepEqual(calls.filter(x=>x.path.startsWith('/api/erp-local/estoque/')),[]);
 assert.equal(dom.window.eval('p2DicaBling()'),'Obrigatório. Vem do Bling até a troca.');
 assert.equal(dom.window.eval('transferDone()'),'Transferência lançada. Os saldos atualizam em alguns minutos.');
});

// M-363 (03/12/2026): a lista Produtos com uma linha por número — as tags de envio lado a lado em Estoque e a
// soma em Total. Os comandos continuam por código: o que um filtro ou a busca escondeu nunca vai no envio.
const m363Tags=['.sp','.cd','.ra','.ci','.pi','.dv'],m363Col=['.cd','.ci','.dv','.pi','.ra','.sp','total'];
let m363Lugar=0;
const m363P=(sku,disponivel,extra={})=>({sku,name:`Produto ${sku}`,kind:'simple',position:9000-m363Lugar++,components:[],price:'1',cost_price:null,balances:[{depot:'geral',physical:disponivel===null?null:String(disponivel),reserved:disponivel===null?null:'0',available:disponivel===null?null:String(disponivel)}],details:{version:3,status:'active'},category:{id:'c1'},...extra});
const m363Kit=(sku,n)=>m363P(sku,n,{kind:'kit',components:sku.split('+').map(s=>({sku:s,quantity:'1'})),category:{id:'c2'}});
const m363Mala={category:{id:'c3'}};
// Os números do exemplo do pedido (03/12).
const m363Rows=()=>[
 m363P('dg054.sp',152),m363P('dg054.ci',118),m363P('a019.cd',2598),m363P('a019.ci',97),m363P('a019.pi',86),m363P('a019.ra',100),m363P('a019.sp',97),
 m363Kit('dg054.sp+a003.sp+a004.sp',103),m363Kit('dg054.ci+a003.ci+a004.ci',89),m363Kit('dg054.ci+a003.sp',7),
 m363P('b025.12',84,m363Mala),m363P('z2827.us',1),m363P('zABS-01.sp',0),
];
async function m363Page({products=m363Rows(),routes={},tags=m363Tags,...options}={}){
 const c=await p2Page({products,...options,routes:{
  '/api/produto-cadastros/listas':{body:{categorias:['Celular','Mala'],tags_envio:tags}},
  '/api/erp-local/stock-movements':(_,x)=>({body:{...p2Moves,items:[],bling:null,sku:new URL(x.url,'http://x').searchParams.get('sku')}}),
  '/api/erp-local/commands':body=>({body:{ok:true,kind:body.kind}}),
  '/api/erp-local/catalog/bulk-category':body=>({body:{changed:body.skus.length,skipped:[]}}),
  '/api/erp-local/catalog/bulk-price':body=>({body:{changed:body.skus.length}}),
  '/api/produtos/trocar-tag/previa':body=>({body:{itens:body.skus.map(sku=>({sku,novo:sku+'x',acao:'alterar',motivo:null})),alterar:body.skus.length,pular:0}}),
  '/api/produtos/trocar-tag':body=>({body:{itens:body.skus.map(sku=>({sku,novo:sku+'x',estado:'ok',motivo:null})),ok:body.skus.length,pulado:0,falhou:0}}),
  ...routes}});
 await tick(8);
 const {dom,document:d}=c;
 c.linha=sku=>d.querySelector(`[data-product-select="${sku}"]`)?.closest('tr');
 c.saldos=sku=>[...c.linha(sku).querySelectorAll('.p2-saldo')].map(td=>td.textContent);
 c.conta=()=>barCount(d).replace('×','');
 c.pager=()=>d.querySelector('.product-list .reference-pager span').textContent;
 c.marcados=()=>dom.window.__erp('[...productSelection].sort().join(" ")');
 // O que a lixeira, a categoria em massa e a troca de tag mandam ao servidor agora (o corpo de verdade).
 c.lixeira=async()=>{
  const n=c.called('/api/erp-local/commands').length;d.querySelector('[data-product-delete]').click();
  const form=d.getElementById('product-delete-form');if(!form)return null;
  const texto=form.querySelector('p').textContent;c.submit(form);await tick(12);
  return {texto,itens:c.called('/api/erp-local/commands').slice(n).flatMap(x=>x.body.payload.items)};
 };
 c.massa=async(campos,valores={})=>{
  if(!d.querySelector('[data-bar-menu-box=config]'))d.querySelector('[data-bar-menu=config]').click();
  const box=d.querySelector('[data-bar-menu-box=config]');
  for(const k of campos)c.change(box.querySelector(`[data-bulk-on=${k}]`),true);
  for(const [k,v] of Object.entries(valores))c.change(box.querySelector(`[data-bulk-field="${k}"]`),v);
  const codigos=box.querySelector('[data-bulk-codes]')?.textContent,aplicar=box.querySelector('[data-bulk-apply]').textContent;
  box.querySelector('[data-bulk-apply]').click();await tick(12);return {codigos,aplicar};
 };
 c.aviso=()=>d.getElementById('notice').textContent;
 return c;
}

test('M-363: one row per number — the tags side by side (A–Z) and the Total, the two floors of the header, the widths, the numbers of the request and the code without the tag',async()=>{
 const c=await m363Page(),d=c.document;
 // 13 códigos em 7 linhas, no lugar do 1º código de cada número.
 assert.deepEqual(listed(d),['dg054.sp','a019.cd','dg054.sp+a003.sp+a004.sp','dg054.ci+a003.sp','b025.12','z2827.us','zABS-01.sp']);
 assert.equal(c.conta(),'7 produtos · 0 selecionados');assert.equal(c.pager(),'1–7 de 7');
 const [andar1,andar2]=d.querySelectorAll('.product-list table.p2-list thead tr');
 assert.deepEqual(cellsOf(andar1),['','Descrição','Condição','Produto modelo','Cor','Código','Modelo do certificado','Custo','Estoque']);
 assert.deepEqual(cellsOf(andar2),['.cd','.ci','.dv','.pi','.ra','.sp','Total']);
 const estoque=andar1.querySelector('[data-column=stock]');
 assert.equal(estoque.colSpan,7);assert.equal(estoque.rowSpan,1);
 assert.ok([...andar1.children].filter(th=>th!==estoque).every(th=>th.rowSpan===2),'os outros títulos ocupam os dois andares');
 assert.deepEqual([...d.querySelectorAll('.product-list col')].slice(-7).map(x=>x.className),[...Array(6).fill('p2-col-tag'),'p2-col-total']);
 assert.equal(d.querySelector('.product-list table.p2-list').style.minWidth,`${32+280+110+130+90+130+156+110+6*50+64}px`);
 assert.deepEqual(c.saldos('dg054.sp'),['—','118','—','—','—','152','270']);
 assert.deepEqual(c.saldos('a019.cd'),['2.598','97','—','86','100','97','2.978']);
 assert.deepEqual(c.saldos('dg054.sp+a003.sp+a004.sp'),['—','89','—','—','—','103','192']);
 assert.deepEqual(c.saldos('dg054.ci+a003.sp'),['—','—','—','—','—','—','7'],'o kit misto só aparece no Total');
 assert.deepEqual(c.saldos('b025.12'),['84','—','—','—','—','—','84'],'a mala sem tag no código, no .cd');
 assert.deepEqual(c.saldos('z2827.us'),['—','—','—','—','—','—','1'],'fora das tags: só o Total');
 const codigo=sku=>cellsOf(c.linha(sku))[5];
 assert.deepEqual(['dg054.sp','dg054.sp+a003.sp+a004.sp','b025.12','z2827.us','zABS-01.sp'].map(codigo),['dg054','dg054+a003+a004','b025.12','z2827.us','zABS-01']);
 // Busca: 1 linha para os dois códigos; "1 produto".
 searchFor(c.dom,d,'b025');assert.equal(c.conta(),'1 produto · 0 selecionados');assert.equal(c.pager(),'1–1 de 1');searchFor(c.dom,d,'');
 // Layout › Estoque mostra ou esconde todas; sem ela, um andar só.
 d.querySelector('[data-bar-menu=layout]').click();c.change(d.querySelector('[data-layout-column=stock]'),false);
 assert.equal(d.querySelectorAll('.product-list thead tr').length,1);assert.equal(d.querySelector('.product-list .p2-saldo,.product-list .p2-col-tag'),null);
 assert.equal(d.querySelector('.product-list table.p2-list').style.minWidth,`${32+280+110+130+90+130+156+110}px`);
 c.change(d.querySelector('[data-layout-column=stock]'),true);assert.deepEqual(c.saldos('dg054.sp').at(-1),'270');
 assert.equal(c.requests.length,0,'nada gravado');
});

test('M-363: a click on a tag opens the stock of that code — outline only on that cell, the row blue, again closes; "—" and the Total open nothing',async()=>{
 const c=await m363Page(),d=c.document,side=()=>d.querySelector('.p2-split > .p2-side');
 const botao=sku=>d.querySelector(`.p2-split-list [data-stock-side="${sku}"]`),abertas=()=>[...d.querySelectorAll('.p2-list td.is-open')].map(td=>td.querySelector('button').dataset.stockSide);
 botao('dg054.ci').click();await tick();
 assert.deepEqual(abertas(),['dg054.ci'],'contorno só na célula clicada');assert.ok(c.linha('dg054.sp').classList.contains('is-open'));
 assert.equal(side().querySelector('.p2-fact strong').textContent,'.ci');assert.equal(side().querySelector('.p2-side-code'),null,'a linha está à vista');
 assert.deepEqual(c.called('/api/erp-local/stock-movements').map(x=>x.url),['/api/erp-local/stock-movements?sku=dg054.ci&depot=']);
 // Outra tag da mesma linha troca; o 2º clique na mesma fecha.
 botao('dg054.sp').click();await tick();assert.deepEqual(abertas(),['dg054.sp']);assert.equal(side().querySelector('.p2-fact strong').textContent,'.sp');
 botao('dg054.sp').click();await tick();assert.equal(side(),null);assert.equal(d.querySelector('.p2-list tr.is-open'),null);
 // O Total e o "—": sem botão e sem nada ao clicar, com o quadro fechado ou aberto.
 const total=()=>c.linha('dg054.sp').querySelector('.p2-total'),vazia=()=>c.linha('dg054.sp').querySelector('.p2-saldo');
 const lidos=c.calls.length;
 for(const td of [total(),vazia(),c.linha('z2827.us').querySelector('.p2-total')]){assert.equal(td.querySelector('*'),null);td.click();await tick();assert.equal(side(),null);}
 assert.equal(c.calls.length,lidos);
 botao('dg054.ci').click();await tick();total().click();await tick();assert.deepEqual(abertas(),['dg054.ci']);
 // Um filtro que esconde o .ci: a linha continua na tela (pelo .sp), então o quadro dele também; a busca que tira a linha fecha.
 c.change([...openMenu(d,'tag').querySelectorAll('label')].find(l=>l.textContent.trim()==='.ci').querySelector('input'),false);await tick();
 assert.deepEqual(abertas(),['dg054.ci'],'os números são do produto inteiro');
 d.body.click();searchFor(c.dom,d,'a019');await tick();assert.equal(side(),null,'a linha sumiu');
});

test('M-363: a filter that leaves one code — the numbers stay whole, and the box, Selecionar todos, the bin, the bulk change and the tag swap reach ONLY that code (the body sent)',async()=>{
 const c=await m363Page(),{dom,document:d}=c;dom.window.confirm=t=>{c.confirmado=t;return true;};
 onlyThese(dom,d,'tag',['.sp']);d.body.click();
 assert.deepEqual(listed(d),['dg054.sp','a019.sp','dg054.sp+a003.sp+a004.sp','dg054.ci+a003.sp','zABS-01.sp']);
 assert.deepEqual(c.saldos('dg054.sp'),['—','118','—','—','—','152','270'],'os números são do produto inteiro');
 c.pick('dg054.sp');assert.equal(c.marcados(),'dg054.sp');assert.ok(d.querySelector('[data-product-select="dg054.sp"]').checked);
 // Lixeira: diz quantos e quais, e manda só ele.
 assert.deepEqual(await c.lixeira(),{texto:'1 código será movido para Excluídos: dg054.sp. Documentos, movimentos e histórico são preservados; produtos com estoque ou que compõem kits são recusados.',itens:[{sku:'dg054.sp',version:3}]});
 // Categoria, Preço e Tag em massa, com duas linhas marcadas.
 c.pick('dg054.sp');c.pick('a019.sp');
 const r=await c.massa(['category','price','tag'],{'price.amount':'10','tag.value':'.cd'});
 assert.deepEqual(r,{codigos:'a019.sp, dg054.sp',aplicar:'Aplicar aos 2 itens'});assert.equal(c.confirmado,'Alterar o preço de 2 códigos: a019.sp, dg054.sp?');
 for(const p of ['/api/erp-local/catalog/bulk-category','/api/erp-local/catalog/bulk-price','/api/produtos/trocar-tag/previa'])assert.deepEqual(c.called(p).map(x=>x.body.skus),[['dg054.sp','a019.sp']],p);
 d.querySelector('[data-tag-confirm]').click();await tick(8);assert.deepEqual(c.called('/api/produtos/trocar-tag').map(x=>x.body.skus),[['dg054.sp','a019.sp']]);
 d.querySelector('[data-tag-close]').click();await tick(8);
 // "Selecionar todos" também: só o que passou no filtro.
 d.querySelector('[data-product-selection-clear]').click();c.change(d.getElementById('products-all'),true);
 assert.ok(c.marcados().split(' ').every(s=>s.endsWith('.sp')),c.marcados());assert.match(c.marcados(),/dg054\.sp/);assert.doesNotMatch(c.marcados(),/(^| )dg054\.ci( |$)/);
});

test('M-363: the search hides a marked code — nothing sent touches it, the box shows the dash, and the × still clears everything',async()=>{
 const c=await m363Page(),{dom,document:d}=c;dom.window.confirm=()=>true;
 c.pick('dg054.sp');c.pick('a019.cd');assert.equal(c.marcados(),'a019.cd a019.ci a019.pi a019.ra a019.sp dg054.ci dg054.sp');
 assert.equal(c.conta(),'7 produtos · 2 selecionados','conta linhas');
 searchFor(dom,d,'dg054.ci');assert.equal(listed(d)[0],'dg054.ci');
 assert.equal(c.marcados().split(' ').length,7,'a busca não desmarca, como hoje');
 assert.deepEqual((await c.lixeira()).itens,[{sku:'dg054.ci',version:3}],'só o que a busca mostra');
 c.pick('dg054.ci');c.pick('dg054.ci');
 const r=await c.massa(['category'],{});assert.equal(r.codigos,'dg054.ci');
 assert.deepEqual(c.called('/api/erp-local/catalog/bulk-category').map(x=>x.body.skus),[['dg054.ci']]);
 // Só parte marcada: o traço; marcar a linha completa, e desmarcar tira todos os códigos dela.
 d.querySelector('[data-product-selection-clear]')?.click();searchFor(dom,d,'dg054.sp');c.pick('dg054.sp');searchFor(dom,d,'');
 const caixa=()=>d.querySelector('[data-product-select="dg054.sp"]');
 assert.deepEqual([caixa().checked,caixa().indeterminate,caixa().hasAttribute('data-product-parcial')],[false,true,true]);
 c.change(caixa(),true);assert.equal(c.marcados(),'dg054.ci dg054.sp');assert.deepEqual([caixa().checked,caixa().indeterminate],[true,false]);
 c.change(caixa(),false);assert.equal(c.marcados(),'');
 // Trocar um filtro limpa a seleção, como hoje.
 c.pick('dg054.sp');onlyThese(dom,d,'tag',['.sp']);assert.equal(c.marcados(),'');
});

test('M-363: the confirmation says how many and which codes (after 10, "e mais N"), and what it names is what is sent',async()=>{
 const c=await m363Page(),{dom,document:d}=c,textos=[];dom.window.confirm=t=>{textos.push(t);return false;};
 c.pick('a019.cd');
 const um=await c.lixeira();assert.match(um.texto,/^5 códigos serão movidos para Excluídos: a019\.cd, a019\.ci, a019\.pi, a019\.ra, a019\.sp\. /);
 assert.deepEqual(um.itens.map(i=>i.sku).sort(),['a019.cd','a019.ci','a019.pi','a019.ra','a019.sp']);
 d.querySelector('[data-product-selection-clear]')?.click();c.change(d.getElementById('products-all'),true);
 const todos=c.marcados().split(' ').sort((a,b)=>a.localeCompare(b,'pt-BR',{numeric:true})),primeiros=todos.slice(0,10).join(', ');assert.equal(todos.length,13);
 assert.equal((await c.massa(['price'],{'price.amount':'10'})).codigos,`${primeiros} e mais 3`);
 assert.deepEqual(textos,[`Alterar o preço de 13 códigos: ${primeiros} e mais 3?`]);
 assert.equal(c.called('/api/erp-local/catalog/bulk-price').length,0,'recusado: nada vai');
 d.body.click();
 const varios=await c.lixeira();assert.match(varios.texto,/^13 códigos serão movidos para Excluídos: .* e mais 3\. /);
 assert.deepEqual(varios.itens.map(i=>i.sku).sort(),[...todos].sort());
});

test('M-363: swapping the tag with two codes of the same number marked — that number stays out with the notice; alone, no request; with the filter on one tag, it goes',async()=>{
 const c=await m363Page(),{dom,document:d}=c,aviso='Mais de um código marcado: dg054. Filtre uma tag em Tags.';dom.window.confirm=()=>true;
 c.pick('dg054.sp');await c.massa(['tag'],{'tag.value':'.cd'});
 assert.equal(c.called('/api/produtos/trocar-tag/previa').length,0);assert.equal(d.getElementById('p2-tag-dialog'),null);assert.equal(c.aviso(),aviso);
 // Com outro de um código só: só o outro vai, e a janela diz por quê.
 c.pick('b025.12');await c.massa(['tag'],{'tag.value':'.cd'});
 assert.deepEqual(c.called('/api/produtos/trocar-tag/previa').map(x=>x.body),[{skus:['b025.12'],tag:'.cd'}]);
 assert.equal(d.querySelector('#p2-tag-dialog .p2-tag-warning').textContent,aviso);
 d.querySelector('[data-tag-confirm]').click();await tick(8);
 assert.deepEqual(c.called('/api/produtos/trocar-tag').map(x=>x.body.skus),[['b025.12']]);d.querySelector('[data-tag-close]').click();await tick(8);
 // Vários números repetidos: todos no aviso. Categoria não tem essa trava: vai por código.
 if(!c.marcados().includes('dg054'))c.pick('dg054.sp');c.pick('a019.cd');
 await c.massa(['category','tag'],{'tag.value':'.cd'});
 assert.match(c.aviso(),/Mais de um código marcado: a019, dg054\. Filtre uma tag em Tags\./);
 assert.deepEqual(c.called('/api/erp-local/catalog/bulk-category').at(-1).body.skus.filter(s=>/^(dg054|a019)\.\w+$/.test(s)).length,7);
 // Filtrando uma tag em Tags, um código por número.
 onlyThese(dom,d,'tag',['.sp']);d.body.click();c.pick('dg054.sp');await c.massa(['tag'],{'tag.value':'.cd'});
 assert.deepEqual(c.called('/api/produtos/trocar-tag/previa').at(-1).body.skus,['dg054.sp']);
});

test('M-363: live — the balance that changed and the recent launch move the tag AND the Total; the other cells stay',async()=>{
 const c=await m300Page({routes:{'/api/produto-cadastros/listas':{body:{categorias:['Mala'],tags_envio:m363Tags}},'/api/estoque/saidas':m300Ok('S1')}}),d=c.document;
 const linha=()=>[...d.querySelector('[data-stock-side="a900.cd"]').closest('tr').querySelectorAll('.p2-saldo')].map(td=>td.textContent);
 assert.deepEqual(linha(),['30','—','—','—','—','5','35']);
 const tr=d.querySelector('[data-stock-side="a900.cd"]').closest('tr');
 c.w.launch('a900.sp',-2);await c.tickAt(10000);
 assert.deepEqual(linha(),['30','—','—','—','—','3','33']);
 assert.equal(d.querySelector('[data-stock-side="a900.cd"]').closest('tr'),tr,'a lista não é redesenhada');
 await c.open('a900.cd');await c.send('saida',10,'avaria');
 assert.equal(c.notice(),'Saída lançada.');assert.deepEqual(linha(),['20','—','—','—','—','3','23'],'o lançamento recente');
 assert.equal(c.cell('a900.sp'),'3');assert.equal(d.querySelector('[data-stock-total]').querySelector('button'),null);
});

test('M-363: the live balance changes the Estoque filter with the bulk menu open — only what the menu named and still passes is sent',async()=>{
 const c=await m300Page({stock:{'a900.cd':30,'a901.sp':1},routes:{'/api/produto-cadastros/listas':{body:{categorias:['Mala'],tags_envio:m363Tags}},'/api/erp-local/catalog/bulk-category':body=>({body:{changed:body.skus.length,skipped:[]}})}}),{dom,document:d}=c;
 onlyThese(dom,d,'stock',['Positivo']);d.body.click();searchFor(dom,d,'a90');c.pick('a900.cd');c.pick('a901.sp');
 // Zerou ao vivo: o menu abre sem o a901.sp. Voltou a ter saldo com o menu aberto: continua fora do envio.
 c.w.launch('a901.sp',-1);await c.tickAt(10000);d.querySelector('[data-bar-menu=config]').click();
 const box=()=>d.querySelector('[data-bar-menu-box=config]');assert.equal(box().querySelector('[data-bulk-codes]').textContent,'a900.cd');
 c.w.launch('a901.sp',5);await c.tickAt(10000);
 assert.equal(box().querySelector('[data-bulk-codes]').textContent,'a900.cd');assert.ok(dom.window.productSelected().includes('a901.sp'),'marcado e de volta ao filtro');
 c.change(box().querySelector('[data-bulk-on=category]'),true);assert.equal(box().querySelector('[data-bulk-apply]').textContent,'Aplicar ao item');
 box().querySelector('[data-bulk-apply]').click();await tick(12);
 assert.deepEqual(c.called('/api/erp-local/catalog/bulk-category').map(x=>x.body.skus),[['a900.cd']]);
});

// Revisão da M-363: depois de um envio que pode ter gravado, o mesmo menu repete os MESMOS códigos.
test('M-363: bulk price without an answer — the same menu repeats the same codes with the same operation_key, even when the live balance takes one out of the filter',async()=>{
 const keys=[];let cai=true;
 const c=await m300Page({stock:{'a900.cd':30,'a901.sp':1},routes:{'/api/produto-cadastros/listas':{body:{categorias:['Mala'],tags_envio:m363Tags}},
  '/api/erp-local/catalog/bulk-price':body=>{keys.push(body.operation_key);if(cai)return new Error('rede');return {body:{changed:body.skus.length,changes:[],replayed:keys.indexOf(body.operation_key)<keys.length-1}};}}}),{dom,document:d}=c,textos=[];
 dom.window.confirm=t=>{textos.push(t);return true;};
 onlyThese(dom,d,'stock',['Positivo']);d.body.click();searchFor(dom,d,'a90');c.pick('a900.cd');c.pick('a901.sp');d.querySelector('[data-bar-menu=config]').click();
 const box=()=>d.querySelector('[data-bar-menu-box=config]'),enviados=()=>c.called('/api/erp-local/catalog/bulk-price').map(x=>x.body);
 c.change(box().querySelector('[data-bulk-on=price]'),true);c.change(box().querySelector('[data-bulk-field="price.action"]'),'increase');c.change(box().querySelector('[data-bulk-field="price.mode"]'),'percent');c.change(box().querySelector('[data-bulk-field="price.amount"]'),'10');
 box().querySelector('[data-bulk-apply]').click();await tick(12);assert.equal(c.notice(),uncertainText);
 // O a901.sp zera ao vivo (sai do filtro Estoque) e a lista é redesenhada: o menu continua com os dois.
 c.w.launch('a901.sp',-1);await c.tickAt(10000);assert.deepEqual([...dom.window.productSelected()],['a900.cd']);
 assert.equal(box().querySelector('[data-bulk-apply]').textContent,'Aplicar aos 2 itens');dom.window.eval('render()');
 assert.equal(box().querySelector('[data-bulk-codes]').textContent,'a900.cd, a901.sp');assert.equal(box().querySelector('[data-bulk-count]').textContent,'2 itens selecionados');
 cai=false;box().querySelector('[data-bulk-apply]').click();await tick(12);
 assert.deepEqual(enviados()[1],enviados()[0],'o mesmo envio, com a mesma chave');assert.deepEqual(enviados()[1].skus,['a900.cd','a901.sp']);
 assert.deepEqual(textos,Array(2).fill('Alterar o preço de 2 códigos: a900.cd, a901.sp?'));
 assert.equal(c.notice(),'Esse preço já tinha sido aplicado (2 códigos): nada foi alterado de novo');
 // Menu novo: outra operação, só com o que passa no filtro agora.
 assert.equal(box(),null);d.querySelector('[data-bar-menu=config]').click();assert.equal(box().querySelector('[data-bulk-codes]').textContent,'a900.cd');
});

test('M-363: category and price together, the price without an answer — the new category takes the codes out of the filter and the same menu still repeats them',async()=>{
 let mudou=false,cai=true,estado;
 const products=[m363P('dg054.ci',3),m363P('dg054.sp',5),m363P('b025.12',84,m363Mala)];
 const c=await m363Page({products,routes:{
  '/api/erp-local/state':()=>({body:{...estado,products:mudou?products.map(p=>({...p,...m363Mala})):products}}),
  '/api/erp-local/catalog/bulk-category':body=>{mudou=true;return {body:{changed:body.skus.length,skipped:[]}};},
  '/api/erp-local/catalog/bulk-price':body=>cai?new Error('rede'):{body:{changed:body.skus.length,replayed:true}},
 }}),{dom,document:d}=c,box=()=>d.querySelector('[data-bar-menu-box=config]');
 estado=JSON.parse(dom.window.__erp('JSON.stringify(state)'));dom.window.confirm=()=>true;
 onlyThese(dom,d,'category',['Celular']);d.body.click();assert.deepEqual(listed(d),['dg054.ci']);c.pick('dg054.ci');
 await c.massa(['category','price'],{'category.value':'Mala','price.action':'increase','price.mode':'percent','price.amount':'10'});
 assert.match(c.aviso(),/^Categoria alterada em 2 códigos · Pode ter sido gravado/);
 assert.deepEqual(listed(d),[],'saíram do filtro');assert.ok(box(),'o menu fica aberto para repetir');
 assert.deepEqual([box().querySelector('[data-bulk-count]').textContent,box().querySelector('[data-bulk-codes]').textContent],['2 itens selecionados','dg054.ci, dg054.sp']);
 const go=box().querySelector('[data-bulk-apply]');assert.equal(go.disabled,false);cai=false;go.click();await tick(12);
 const [um,dois]=c.called('/api/erp-local/catalog/bulk-price').map(x=>x.body);assert.deepEqual(dois,um);
 assert.match(c.aviso(),/Esse preço já tinha sido aplicado \(2 códigos\)/);
});

test('M-363: a refusal that wrote nothing does not hold the codes — the same menu goes back to what passes in the filters; after something was written, it holds',async()=>{
 const c=await m300Page({stock:{'a900.cd':30,'a901.sp':1},routes:{'/api/produto-cadastros/listas':{body:{categorias:['Mala'],tags_envio:m363Tags}},
  '/api/erp-local/catalog/bulk-price':{status:422,body:{code:'price_negative',message:'O preço ficaria negativo.'}},
  '/api/erp-local/catalog/bulk-category':body=>({body:{changed:body.skus.length,skipped:[]}})}}),{dom,document:d}=c;dom.window.confirm=()=>true;
 const box=()=>d.querySelector('[data-bar-menu-box=config]'),aplicar=async()=>{box().querySelector('[data-bulk-apply]').click();await tick(12);};
 onlyThese(dom,d,'stock',['Positivo']);d.body.click();searchFor(dom,d,'a90');c.pick('a900.cd');c.pick('a901.sp');d.querySelector('[data-bar-menu=config]').click();
 c.change(box().querySelector('[data-bulk-on=price]'),true);c.change(box().querySelector('[data-bulk-field="price.amount"]'),'10');
 await aplicar();assert.equal(c.notice(),'O preço ficaria negativo.');
 c.w.launch('a901.sp',-1);await c.tickAt(10000);await aplicar();
 assert.deepEqual(c.called('/api/erp-local/catalog/bulk-price').map(x=>x.body.skus),[['a900.cd','a901.sp'],['a900.cd']]);
 // A categoria gravou e o preço foi recusado: corrige o valor no mesmo menu, com os mesmos códigos.
 c.w.launch('a901.sp',1);await c.tickAt(10000);d.body.click();d.querySelector('[data-bar-menu=config]').click();
 c.change(box().querySelector('[data-bulk-on=category]'),true);c.change(box().querySelector('[data-bulk-on=price]'),true);c.change(box().querySelector('[data-bulk-field="price.amount"]'),'10');
 await aplicar();c.w.launch('a901.sp',-1);await c.tickAt(10000);c.change(box().querySelector('[data-bulk-on=category]'),false);
 for(let i=0;i<2;i++){await aplicar();assert.deepEqual(c.called('/api/erp-local/catalog/bulk-price').at(-1).body.skus,['a900.cd','a901.sp']);}
});

test('M-363: the notices of the bulk change count codes, like the confirmation — the limits of the price and of the tag and the results',async()=>{
 const tags=['.ci','.ra','.sp'],products=Array.from({length:1050},(_,i)=>m363P(`dg${1000+Math.floor(i/3)}${tags[i%3]}`,1));
 const c=await m363Page({products}),{dom,document:d}=c;dom.window.confirm=()=>true;
 c.change(d.getElementById('products-all'),true);assert.equal(c.conta(),'350 produtos · 100 selecionados');
 await c.massa(['tag'],{'tag.value':'.cd'});assert.equal(c.aviso(),'A troca de tag aceita até 200 códigos por vez: marque menos itens.');d.body.click();
 dom.window.__erp('for(const p of state.products)productSelection.add(p.sku);render()');
 await c.massa(['price'],{'price.amount':'10'});assert.equal(c.aviso(),'O preço aceita até 1.000 códigos por vez: marque menos itens.');d.body.click();
 d.querySelector('[data-product-selection-clear]').click();c.pick('dg1000.ci');assert.equal(c.conta(),'350 produtos · 1 selecionado');
 await c.massa(['category','price'],{'price.amount':'10'});assert.equal(c.aviso(),'Categoria alterada em 3 códigos · Preço alterado em 3 códigos');
});

test('M-363: the summary narrows the list — the frame scrolls to the clicked cell, and the next drawing keeps it there',async()=>{
 const c=await m363Page(),{dom,document:d}=c,w=dom.window,rect=(left,width)=>({left,right:left+width,width,top:0,bottom:34,height:34});
 const frame=()=>d.querySelector('.product-list .p2-list-frame'),botao=sku=>d.querySelector(`.p2-split-list [data-stock-side="${sku}"]`);
 // A tabela mede 1.402px (a soma das colunas); a moldura, 1.656px sem o resumo e 1.240px com ele.
 const largura=()=>d.querySelector('.p2-split > .p2-side')?1240:1656,col={'.ci':1088,'.sp':1288};
 Object.defineProperty(w.HTMLElement.prototype,'clientWidth',{configurable:true,get(){return this===frame()?largura():0;}});
 w.HTMLElement.prototype.getBoundingClientRect=function(){
  if(this===frame())return rect(10,largura());
  const tag=this.matches('.p2-list td.is-open')&&this.querySelector('button').dataset.stockSide.slice(-3);
  return tag?rect(10+col[tag]-frame().scrollLeft,50):rect(0,0);
 };
 botao('dg054.sp').click();await tick(12);assert.equal(frame().scrollLeft,1288+50-1240,'a .sp inteira à vista');
 // A releitura de cada minuto, a caixinha e os menus redesenham a lista: a moldura fica onde está.
 frame().dispatchEvent(new w.Event('scroll'));w.eval('render()');assert.equal(frame().scrollLeft,98);
 c.pick('a019.cd');assert.equal(frame().scrollLeft,98);await w.eval('refresh()');await tick(12);assert.equal(frame().scrollLeft,98);
 // A que já está à vista não mexe na moldura; a que ficou à esquerda volta.
 botao('dg054.ci').click();await tick(12);assert.equal(frame().scrollLeft,98);
 frame().scrollLeft=1200;frame().dispatchEvent(new w.Event('scroll'));botao('dg054.sp').click();await tick(12);assert.equal(frame().scrollLeft,1200);
 botao('dg054.ci').click();await tick(12);assert.equal(frame().scrollLeft,1088);
});

test('M-363: the filters — Estoque looks at the Total (the Excel keeps the one of the code), and .cd in Tags brings the bag and the appliance without a tag',async()=>{
 const products=[m363P('dg054.ci',0),m363P('dg054.sp',5),m363P('dg055.ci',0),m363P('dg055.sp',0),m363P('dg056.ci',-3),m363P('dg056.sp',2),m363P('b025.12',84,m363Mala),m363P('z9.us',1)];
 const c=await m363Page({products}),{dom,document:d}=c;
 const opcoes=[...openMenu(d,'stock').querySelectorAll('label')].map(l=>l.textContent.trim());d.body.click();
 const so=async nome=>{onlyThese(dom,d,'stock',[opcoes.find(o=>o.toLowerCase().includes(nome))]);const r=listed(d);d.body.click();return r;};
 const com=await so('positivo').catch(()=>null);
 assert.ok(com,`opções: ${opcoes.join(' | ')}`);
 assert.deepEqual(com,['dg054.ci','b025.12','z9.us'],'dg054.ci tem 0, mas o número tem 5');
 allOf(d,'stock');d.body.click();
 onlyThese(dom,d,'tag',['.cd']);assert.deepEqual(listed(d),['b025.12']);
});

test('M-363: the main code is the first active one (the Descrição opens it), the unknown balance is "—" and never 0 in the sum',async()=>{
 const products=[m363P('dg054.ci',3,{name:'Velho',details:{version:1,status:'inactive'}}),m363P('dg054.sp',5,{name:'Atual'}),m363P('dg055.ci',null),m363P('dg055.sp',4),m363P('dg056.sp',null)];
 const c=await m363Page({products}),{dom,document:d}=c;
 // Com os dois à vista, a linha é do ativo; só com os inativos, do inativo (o 1º da linha).
 if(!c.linha('dg054.sp')){allOf(d,'status');d.body.click();}
 assert.ok(c.linha('dg054.sp'));assert.match(cellsOf(c.linha('dg054.sp'))[1],/Atual/);assert.equal(c.linha('dg054.ci'),undefined);
 assert.equal(c.linha('dg054.sp').querySelector('[data-edit-product]').dataset.editProduct,'dg054.sp');
 // A regra da função única: um saldo que ninguém sabe deixa a soma "—"; o serviço fica fora dela.
 assert.deepEqual(c.saldos('dg055.ci'),['—','—','—','—','—','4','—']);
 assert.deepEqual(c.saldos('dg056.sp'),['—','—','—','—','—','—','—'],'não vira 0');
 // O quadro do código sem saldo conhecido abre, como hoje (o botão é dele).
 assert.equal(c.linha('dg055.ci').querySelector('[data-stock-side="dg055.ci"]').textContent,'—');
});

test('M-363: Prioridade (the column and the filter) is the one of the number — the row shows what any code of it has, even when the main code is the one of the tag itself',async()=>{
 const rows=rowsM294().map(p=>p.sku==='dg054.ci'?{...p,details:{version:1,status:'inactive'}}:p.sku==='dg053.sp'?{...p,position:18.5}:p),s=servidorM294(rows);
 const e=await listPage({products:rows,categories:[],routes:{...s.routes,'/api/produto-cadastros/listas':{body:{categorias:['Mala'],tags_envio:['.cd','.ci','.pi','.sp']}}}}),d=e.document;await tick(8);
 e.column('prioridade',true);
 assert.deepEqual(listed(d),['dg052.ci','dg053.sp','dg054.sp','dg115.ci','dg010.pi','dg010.pi+a020.pi','dg099.sp','z2826']);
 assert.deepEqual(['dg052.ci','dg053.sp','dg054.sp','dg010.pi','dg010.pi+a020.pi','z2826'].map(sku=>e.text(sku,'prioridade')),['.sp','.sp','—','—','—','—'],'dg054: com o .ci inativo, nenhum código traz prioridade');
 e.only('prioridade',['.sp']);assert.deepEqual(listed(d),['dg052.ci','dg053.sp','dg115.ci']);
 e.change(d.getElementById('products-all'),true);
 assert.equal(e.dom.window.__erp('[...productSelection].sort().join(" ")'),'dg052.ci dg052.sp dg053.ci dg053.sp dg115.ci dg115.sp','os dois códigos do número passam');
});

test('M-363: 2,715 codes — the page of 100 rows, the count and the pager, and the drawing stays fast',async()=>{
 const tags=['.ci','.sp','.cd'],products=Array.from({length:2715},(_,i)=>m363P(`dg${1000+Math.floor(i/3)}${tags[i%3]}`,i%7));
 const c=await m363Page({products}),{dom,document:d}=c;
 assert.equal(listed(d).length,100);assert.equal(c.conta(),'905 produtos · 0 selecionados');assert.equal(c.pager(),'1–100 de 905');
 c.change(d.getElementById('products-all'),true);assert.equal(c.marcados().split(' ').length,300,'os códigos das 100 linhas da página');
 assert.equal(c.conta(),'905 produtos · 100 selecionados');
 const t=performance.now();searchFor(dom,d,'dg1');const ms=performance.now()-t;assert.ok(ms<3000,`${Math.round(ms)} ms`);
});
