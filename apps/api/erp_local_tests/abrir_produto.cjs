// M-304 (02/12/2026): "Abrir produto" leva ao cadastro do produto na aba Produtos — pelo endereço
// #products/CÓDIGO (a moldura do DaVinci abre o Estoque assim), pela mensagem {tipo:'erp-abrir-produto', sku}
// da janela em volta (só do próprio site e só dela) e pelo link data-open-product (no ERP aberto sozinho).
// As telas de verdade do ERP (os arquivos na ordem do index.html) num navegador de mentira (jsdom), com o
// fetch dublê do Pedidos 2 (pedidos2_dubles.cjs): nada sai daqui e nada é gravado.
const {test,afterEach}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const {createRequire}=require('node:module');
const {randomUUID}=require('node:crypto');
const webRequire=createRequire(path.resolve(__dirname,'../../web/package.json'));
const {JSDOM}=webRequire('jsdom');
const assets=path.resolve(__dirname,'../app/erp_local/static');
const html=fs.readFileSync(path.join(assets,'index.html'),'utf8');
const scripts=[...html.matchAll(/<script src="\/assets\/([^"]+)"/g)].map(m=>m[1]);
const code=scripts.map(name=>fs.readFileSync(path.join(assets,name),'utf8')).join('\n');
const {fake}=require('./pedidos2_dubles.cjs');
const doms=new Set();
afterEach(()=>{for(const dom of doms)dom.window.close();doms.clear();});
const settle=async(n=10)=>{for(let i=0;i<n;i++)await new Promise(r=>setImmediate(r));};
const wait=ms=>new Promise(r=>setTimeout(r,ms));
const ORIGEM='http://127.0.0.1:8765';

// `moldura`: a tela dentro de um DaVinci de mentira (a janela em volta é outra janela do jsdom).
async function setup({hash='',embed=true,moldura=embed,consulta,produtos=[]}={}){
 const dom=new JSDOM(html,{url:`${ORIGEM}/erp${embed?'?embed=1':''}${hash}`,runScripts:'outside-only'});doms.add(dom);
 const w=dom.window,d=w.document,f=fake(consulta===false?{consulta:false}:{});
 // `produtos`: [sku, situação] a mais no cadastro de mentira.
 for(const [sku,status] of produtos)f.state.products.push({sku,name:`Produto ${sku}`,kind:'simple',components:[],balances:[{deposit_id:'geral',available:5}],details:{status}});
 w.crypto.randomUUID=randomUUID;w.HTMLElement.prototype.scrollIntoView=()=>{};w.scrollTo=()=>{};
 w.fetch=(url,options)=>f.handle(url,options);
 let pai=null;
 if(moldura){pai=new JSDOM('<!doctype html><html><body></body></html>',{url:`${ORIGEM}/erp-produtos`});doms.add(pai);Object.defineProperty(w,'parent',{value:pai.window,configurable:true});}
 w.eval(code);
 await settle();await wait(5);await settle();
 const e={dom,w,d,f,pai:pai?.window||null};
 e.screen=()=>d.body.dataset.screen;
 e.tab=()=>d.body.dataset.productsTab;
 e.aberto=()=>d.querySelector('#product-edit-form')?.closest('.panel')?.querySelector('h2,h3')?.textContent?.trim()||null;
 e.busca=()=>d.querySelector('#catalog-search [name=query]')?.value;
 e.notice=()=>d.getElementById('notice').textContent;
 e.de=(data,{origin=ORIGEM,source=e.pai}={})=>{const ev=new w.Event('message');Object.defineProperties(ev,{data:{value:data},origin:{value:origin},source:{value:source}});w.dispatchEvent(ev);};
 // O Fechar do cabeçalho (M-362: em qualquer modo; com mudança, salva).
 e.fechar=()=>d.querySelector('#product-edit-cancel').click();
 e.gravou=()=>f.calls.filter(c=>c.method==='POST'&&c.path==='/api/erp-local/commands');
 return e;
}

test('M-304: #products/CÓDIGO opens the product on the Produtos tab after the list loads — case does not matter, "." "-" "+" and an encoded code work; nothing is written',async()=>{
 let e=await setup({hash:'#products/B112.16.20.24',consulta:false});
 assert.equal(e.screen(),'products');
 assert.equal(e.aberto(),'Produto · b112.16.20.24','sem diferenciar maiúscula');
 assert.equal(e.d.querySelector('#product-edit-form [name=name]').value,'Kit Malas Onda P7 tamanho 16.20.24 Polegadas - Rosa');
 e.fechar();assert.equal(e.tab(),'products','fechado, a aba Produtos');
 assert.deepEqual(e.gravou(),[]);
 e=await setup({hash:'#products/'+encodeURIComponent('dg090.pi+a001.pi')});
 assert.equal(e.aberto(),'Produto · dg090.pi+a001.pi','o kit com "+"');
 e=await setup({hash:'#products/dg090.pi+a001.pi'});
 assert.equal(e.aberto(),'Produto · dg090.pi+a001.pi','"+" sem codificar também');
 // Endereço com "%" quebrado: a tela abre na página pedida, sem cadastro aberto e sem cair.
 e=await setup({hash:'#products/%E0%A4%A'});
 assert.equal(e.screen(),'products');assert.equal(e.aberto(),null);
 // Só a página (#products): a lista de sempre, nada aberto.
 e=await setup({hash:'#products'});
 assert.equal(e.screen(),'products');assert.equal(e.aberto(),null);assert.equal(e.busca(),'');
});

test('M-304: a code that is not in the list opens the Produtos list with the code in the search; nothing is opened or written',async()=>{
 const e=await setup({hash:'#products/dg1021.pi'});
 assert.equal(e.screen(),'products');assert.equal(e.tab(),'products');
 assert.equal(e.aberto(),null);assert.equal(e.busca(),'dg1021.pi');
 assert.deepEqual(e.gravou(),[]);
});

test('M-304: the order code with another tag opens the product of the same code without the tag (as the rule finds it in the Estoque) — active first, deleted never; nothing is written',async()=>{
 // dg090.ci não está no Estoque; o dg090.pi está (o mesmo código sem a tag): abre o dg090.pi.
 let e=await setup({hash:'#products/dg090.ci'});
 assert.equal(e.screen(),'products');assert.equal(e.aberto(),'Produto · dg090.pi');
 // Pela mensagem da moldura, sem diferenciar maiúscula; o kit com "+" também, peça a peça.
 e.de({tipo:'erp-abrir-produto',sku:'A001.SP'});await settle();assert.equal(e.aberto(),'Produto · a001.pi');
 e.de({tipo:'erp-abrir-produto',sku:'dg090.ci+a001.ci'});await settle();assert.equal(e.aberto(),'Produto · dg090.pi+a001.pi');
 // O código exato ganha da outra tag; o kit não serve de "mesmo código" para a peça.
 e.de({tipo:'erp-abrir-produto',sku:'dg090.pi'});await settle();assert.equal(e.aberto(),'Produto · dg090.pi');
 assert.deepEqual(e.gravou(),[]);
 // Sem tag nenhuma que case ("b051" não é o b051.24) e só a própria tag: a lista com o código na busca.
 e=await setup({hash:'#products/b051'});
 assert.equal(e.aberto(),null);assert.equal(e.busca(),'b051');
 e=await setup({hash:'#products/.pi'});
 assert.equal(e.aberto(),null);assert.equal(e.busca(),'.pi');

 // Mais de um com o mesmo código: o ativo (mesmo depois do inativo na ordem A–Z); o excluído nunca.
 const produtos=[['dg555.ci','inactive'],['dg555.sp','active'],['dg556.ci','deleted'],['dg557.ci','inactive']];
 e=await setup({hash:'#products/dg555.pi',produtos});
 assert.equal(e.aberto(),'Produto · dg555.sp');
 e=await setup({hash:'#products/dg556.pi',produtos});
 assert.equal(e.aberto(),null);assert.equal(e.busca(),'dg556.pi');
 e=await setup({hash:'#products/dg557.pi',produtos});
 assert.equal(e.aberto(),'Produto · dg557.ci','só o inativo: abre o inativo');
 assert.deepEqual(e.gravou(),[]);
});

test('M-304: the message from the DaVinci frame opens the product — only from this site and only from the window around; a broken message does nothing',async()=>{
 const e=await setup({hash:'#orders/store',consulta:false});
 assert.equal(e.screen(),'orders');
 // De outro site ou de outra janela: nada.
 e.de({tipo:'erp-abrir-produto',sku:'b051.24'},{origin:'https://outro.exemplo'});await settle();
 e.de({tipo:'erp-abrir-produto',sku:'b051.24'},{source:e.w});await settle();
 e.de({tipo:'erp-abrir-pedido',sku:'b051.24'});await settle();
 e.de({tipo:'erp-abrir-produto',sku:''});await settle();
 e.de(null);await settle();
 assert.equal(e.screen(),'orders');assert.equal(e.aberto(),null);
 // Do próprio site, da janela em volta: abre (sem diferenciar maiúscula).
 e.de({tipo:'erp-abrir-produto',sku:'B051.24'});await settle();
 assert.equal(e.screen(),'products');assert.equal(e.aberto(),'Produto · b051.24');
 // Outro produto pela mensagem (o aberto não tinha mudança): troca.
 e.de({tipo:'erp-abrir-produto',sku:'b111.16'});await settle();assert.equal(e.aberto(),'Produto · b111.16');
 // O mesmo de novo: continua aberto.
 e.de({tipo:'erp-abrir-produto',sku:'b111.16'});await settle();assert.equal(e.aberto(),'Produto · b111.16');
 // Estando na aba Anúncios: volta para a aba Produtos com o cadastro aberto.
 e.fechar();e.d.querySelector('[data-products-view=listings]').click();await settle();assert.equal(e.tab(),'listings');
 e.de({tipo:'erp-abrir-produto',sku:'b111.16'});await settle();assert.equal(e.aberto(),'Produto · b111.16');
 e.fechar();assert.equal(e.tab(),'products');
 assert.deepEqual(e.gravou(),[]);
});

test('M-304/M-362: an open product with unsaved changes stays — the window asks "Salvar as alterações?"; nothing is thrown away without an answer',async()=>{
 const e=await setup({hash:'#products/b051.24',consulta:false});
 assert.equal(e.aberto(),'Produto · b051.24');
 const nome=e.d.querySelector('#product-edit-form [name=name]');nome.value='Mala Bordo 24 nova';nome.dispatchEvent(new e.w.Event('input',{bubbles:true}));
 e.de({tipo:'erp-abrir-produto',sku:'b111.16'});await settle();
 assert.equal(e.aberto(),'Produto · b051.24');assert.equal(e.d.querySelector('#product-edit-form [name=name]').value,'Mala Bordo 24 nova');
 const janela=()=>e.d.getElementById('p2-sair'),responde=async v=>{janela().querySelector(`[data-p2-sair="${v}"]`).click();await settle(20);};
 assert.equal(janela().querySelector('h2').textContent,'Salvar as alterações?');
 // Outro pedido com a janela aberta não abre outra janela. Cancelar: fica, com a mudança.
 e.de({tipo:'erp-abrir-produto',sku:'b111.16'});await settle();assert.equal(e.d.querySelectorAll('#p2-sair').length,1);
 await responde('');assert.equal(janela(),null);
 // O mesmo produto: fica, com a mudança, sem perguntar.
 e.de({tipo:'erp-abrir-produto',sku:'B051.24'});await settle();
 assert.equal(janela(),null);assert.equal(e.aberto(),'Produto · b051.24');assert.equal(e.d.querySelector('#product-edit-form [name=name]').value,'Mala Bordo 24 nova');
 assert.deepEqual(e.gravou(),[]);
 // Não salvar: abre o outro, sem gravar.
 e.de({tipo:'erp-abrir-produto',sku:'b111.16'});await settle();await responde('nao');
 assert.equal(e.aberto(),'Produto · b111.16');assert.deepEqual(e.gravou(),[]);
 // Salvar: grava uma vez o que está aberto e abre o outro.
 const plain=e.f.handle;e.f.handle=async(url,options)=>{const r=await plain(url,options);return String(url).endsWith('/commands')?{ok:true,status:200,json:async()=>({replayed:false})}:r;};
 e.d.querySelector('#product-edit-form [name=name]').value='Outro nome';
 e.de({tipo:'erp-abrir-produto',sku:'b051.24'});await settle();await responde('sim');
 assert.equal(e.aberto(),'Produto · b051.24');
 assert.deepEqual(e.gravou().map(c=>[c.body.kind,c.body.payload.sku,c.body.payload.data.name]),[['product.update','b111.16','Outro nome']]);
});

test('M-304: the data-open-product link — inside DaVinci it asks the frame (and the screen stays); in the ERP opened alone it opens the product here',async()=>{
 let e=await setup({hash:'#orders/store'});
 const recebidas=[];e.pai.addEventListener('message',ev=>recebidas.push(JSON.parse(JSON.stringify(ev.data))));
 const link=d=>{const b=d.createElement('button');b.type='button';b.dataset.openProduct='dg090.pi+a001.pi';b.textContent='Abrir produto';d.body.append(b);return b;};
 link(e.d).click();await wait(5);
 assert.deepEqual(recebidas,[{tipo:'erp-abrir-produto',sku:'dg090.pi+a001.pi'}]);assert.equal(e.screen(),'orders');assert.equal(e.aberto(),null);
 e=await setup({hash:'#orders/store',embed:false,moldura:false});
 link(e.d).click();await settle();
 assert.equal(e.screen(),'products');assert.equal(e.aberto(),'Produto · dg090.pi+a001.pi');
 assert.deepEqual(e.gravou(),[]);
});
