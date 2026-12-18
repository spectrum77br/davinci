// 18/12/2026 — dois pedidos do dono (Eduardo) para a subaba Manutenção da tela Pedidos do ERP, com as telas de verdade
// (os arquivos na ordem do index.html) num navegador de mentira (jsdom). As rotas de verdade ficam no pytest
// (tests/test_manutencao_dv_grupo_1812.py); aqui os dublês no formato de routers/pedido_manutencao.py.
// 1) "Quando ele colocar em salvado, geralmente volta para DV, que é o estoque dela, porque é um usado": na janela
//    Finalizar, a lista de armazéns segue a condição marcada (a prévia manda os armazéns de cada uma): o celular ganha o
//    dv no Salvado e na Sucata e perde no Novo (o dv marcado desmarca); o dv nunca vem marcado sozinho; a nota do celular
//    diz a regra da condição.
// 2) "O usuário thatcher não tem acesso para poder finalizar o produto": quem tem a linha Manutenção dos grupos com
//    Editar (o /me: erp_manutencao_editar; a lista: pode_editar) vê o Finalizar e os campos na consulta, e a prévia, o
//    POST e o PATCH saem da tela; com Ver só, nada disso (o portão da tela, nivel.js, barra).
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
const realCss=['style.css','bling-layout.css'].map(f=>fs.readFileSync(path.join(assets,f),'utf8')).join('\n');
const doms=new Set();
afterEach(()=>{for(const dom of doms)dom.window.close();doms.clear();});
const settle=async(n=12)=>{for(let i=0;i<n;i++)await new Promise(r=>setImmediate(r));};
const {fake,MANUTENCAO,plain}=require('./pedidos2_dubles.cjs');
const ROTA='/api/pedidos-venda/manutencao';

// O pedido do dono (2000014884281193, dg053 celular vendido no ci): ids de lançamento como os do DaVinci (uuid), que o
// portão da tela confere.
const ID='0b6f1c1e-1b0a-4a51-9a2e-6c1f2f0c9d11',ID_MALA='4c2d8e7a-55b1-4f0e-8a77-2b9f3c1d0e22';
const arm=n=>({armazem:`.${n}`,nome:n});
const CEL_NOVO=['ci','pi','ra','sp'].map(arm),CEL_Z=['ci','dv','pi','ra','sp'].map(arm),TODOS=['cd','ci','dv','pi','ra','sp'].map(arm);
const NOME='Uranyx A17 Pro Max 12.128';
const cond=(condicao,codigo,armazens,armazem,texto)=>({condicao,codigo,nome:NOME,texto,aviso:null,erro:null,faltam:[],armazens,armazem});
const base={valor:null,condicao:null,tentar_de_novo:false,erro_entrada:null,estoque_lido:true,estoque_status:null,pode_finalizar:true,finalizado:null,outras_pecas:[{codigo:'a001',condicao:'Novo'}]};
const PREVIAS={
 [ID]:{...base,id:ID,pedido:'2000014884281193',pedido_marketplace:'2000014884281193',pedido_bling:'294668',produto:NOME,codigo:'dg053',quantidade:1,celular:true,
  condicoes:[cond('Novo','dg053',CEL_NOVO,'.ci',`Volta para o dg053 · ${NOME} · Novo · Entrada de 1 unidade no armazém escolhido (não cria z)`),
   cond('Salvado','z2846',CEL_Z,'.ci',`Cria o z2846 · ${NOME} · Salvado, Ativo, Vendas Sim, sem kits · Entrada de 1 unidade no armazém escolhido`),
   cond('Sucata','z2846',CEL_Z,'.ci',`Cria o z2846 · ${NOME} SUCATA · Salvado, Categoria de venda Avulso, Ativo, Vendas Sim, sem kits · Entrada de 1 unidade no armazém escolhido. Na Vendas: sem exigência de preço.`)]},
 [ID_MALA]:{...base,id:ID_MALA,pedido:'261119P0T83BCG',pedido_marketplace:'261119P0T83BCG',pedido_bling:'313530',produto:'Mala Lisa M2',codigo:'b030.18',quantidade:1,celular:false,
  condicoes:[cond('Novo','b030.18',[arm('cd')],'.cd','Volta para o b030.18'),cond('Salvado','z2846',TODOS,null,'Cria o z2846'),cond('Sucata','z2846',TODOS,null,'Cria o z2846 SUCATA')]},
};
const ITENS=[
 {...MANUTENCAO[0],id:ID,pedido_bling:'294668',pedido_marketplace:'2000014884281193',produto:NOME,codigo:'dg053',custo:1450,tecnico:'Ozarias',valor:null},
 {...MANUTENCAO[2],id:ID_MALA,pedido_bling:'313530'},
];
// A Thatcher (role user, tag dv) com a linha Pedidos › Manutenção Ver, Editar e Excluir no grupo e a Pedidos.
const TUDO={view:true,edit:true,delete:true};
const THATCHER={id:'u-thatcher',name:'thatcher',role:'user',status:'active',permissions:{erp_pedidos:TUDO,pedidos_manutencao:TUDO},stock_tags:['dv'],erp:false,erp_movimentacao:false,erp_produtos:false,
 erp_pedidos:true,erp_manutencao:true,erp_manutencao_editar:true,erp_devolucao:false,colunas:{}};
const SO_VER={...THATCHER,permissions:{erp_pedidos:TUDO,pedidos_manutencao:{view:true,edit:false,delete:false}},erp_manutencao_editar:false};

async function setup({me=null,podeEditar=true}={}){
 const portao=me!==null;
 const dom=new JSDOM(portao?html.replace('<body>','<body data-erp-portao="1" class="embedded">'):html,{url:'http://127.0.0.1:8765/erp?embed=1#orders/store',runScripts:'outside-only'});doms.add(dom);
 const w=dom.window,d=w.document;
 const ok=(status,data)=>({ok:status<400,status,headers:{get:()=>null},json:async()=>plain(data)});
 const rotas=async({u})=>{
  if(u.pathname==='/api/auth/me')return ok(200,me);
  if(u.pathname==='/api/pedidos-consulta/lista')return ok(200,{items:[],total:0,offset:0,limit:50,situations:{},opcoes:{plataformas:[],contas:[],equipes:[]}});
  return null;
 };
 const f=fake({manutencao:ITENS,previas:PREVIAS,podeEditar,administrador:!portao,...(portao?{rotas}:{})});
 // O POST como a rota responde quando deu certo (o z criado e a entrada feita no armazém escolhido).
 f.finalizarResp=({id,body})=>{const a=String(body?.armazem||'').replace(/^\./,''),i=f.manutencao.find(x=>x.id===id);const resumo=`Resolvido em 18/12/2026. z2846 criado (${body.condicao}) · entrada no armazém ${a}`;
  Object.assign(i,{finalizado:'2026-12-18',finalizado_resumo:resumo,pode_finalizar:false,estoque_status:'ok'});
  return [200,{id,finalizado:'2026-12-18',condicao:body.condicao,codigo:'z2846',armazem:a,estoque_status:'ok',tentar_de_novo:false,resumo,situacao:'Resolvido',mensagem:'Finalizado: z2846 criado. O pedido passa para Resolvido.'}];};
 w.crypto.randomUUID=randomUUID;w.HTMLElement.prototype.scrollIntoView=()=>{};w.scrollTo=()=>{};
 const st=d.createElement('style');st.textContent=realCss;d.head.append(st);
 w.fetch=(url,options)=>f.handle(url,options);
 w.eval(code+';window.__m={pedir:(u,o)=>fetch(u,o).then(r=>r.status,e=>e.message),barrados:()=>[...erpBarrados]};');
 await settle();
 const e={w,d,f,m:w.__m};
 e.entrar=async()=>{const b=d.querySelector('[data-pv-subaba="manutencao"]');if(b){b.click();await settle();}};
 e.botao=id=>d.querySelector(`[data-pm-finalizar="${id}"]`);
 e.janela=()=>d.getElementById('pm-fin');
 e.q=sel=>e.janela()?.querySelector(sel);
 e.qa=sel=>[...(e.janela()?.querySelectorAll(sel)||[])];
 e.abrir=async id=>{e.botao(id).click();await settle();return e.janela();};
 e.change=async(el,checked)=>{el.checked=checked;el.dispatchEvent(new w.Event('change',{bubbles:true}));await settle(3);};
 e.cond=v=>e.q(`[data-pm-fin-cond][value="${v}"]`);
 e.arm=v=>e.q(`[data-pm-fin-arm][value="${v}"]`);
 e.armazens=()=>e.qa('[data-pm-fin-arm]').map(x=>[x.closest('label').textContent.trim(),x.checked]);
 e.nota=()=>e.q('[data-pm-fin-celular]')?.textContent??null;
 e.ir=()=>e.q('[data-pm-fin-ir]');
 e.calls=(p,m)=>f.calls.filter(c=>c.path===p&&(!m||c.method===m));
 return e;
}

test('18/12 item 1: celular — the armazém list follows the marked condition: Novo without dv, Salvado and Sucata with dv (never pre-checked); a checked dv unchecks on Novo; the celular note tells the rule of the condition',async()=>{
 const e=await setup();await e.entrar();
 await e.abrir(ID);
 assert.ok(e.janela());
 // Nada marcado: os armazéns de todas as condições (o dv vem do Salvado e da Sucata); a nota com as duas regras.
 assert.deepEqual(e.qa('[data-pm-fin-cond]').map(x=>x.checked),[false,false,false]);
 assert.deepEqual(e.armazens(),[['ci',true],['dv',false],['pi',false],['ra',false],['sp',false]]);
 assert.equal(e.nota(),'Celular novo não vai para os armazéns cd e dv. Celular salvado ou sucata não vai para o cd.');
 // Novo: sem o dv; o sugerido (ci) marcado.
 await e.change(e.cond('Novo'),true);
 assert.deepEqual(e.armazens(),[['ci',true],['pi',false],['ra',false],['sp',false]]);
 assert.equal(e.arm('.dv'),null);
 assert.equal(e.nota(),'Celular novo não vai para os armazéns cd e dv.');
 // Salvado: o dv aparece, sem vir marcado (o sugerido segue o ci); a pessoa marca o dv.
 await e.change(e.cond('Salvado'),true);
 assert.deepEqual(e.armazens(),[['ci',true],['dv',false],['pi',false],['ra',false],['sp',false]]);
 assert.equal(e.nota(),'Celular salvado ou sucata não vai para o cd.');
 await e.change(e.arm('.dv'),true);
 assert.deepEqual(e.armazens().filter(([,on])=>on),[['dv',true]]);
 assert.equal(e.ir().disabled,false);
 // Volta para o Novo: o dv some e desmarca (fica o sugerido do Novo); o Finalizar não manda o dv.
 await e.change(e.cond('Novo'),true);
 assert.equal(e.arm('.dv'),null);
 assert.deepEqual(e.armazens().filter(([,on])=>on),[['ci',true]]);
 // Sucata: o dv de novo, sem marcar sozinho.
 await e.change(e.cond('Sucata'),true);
 assert.deepEqual(e.armazens(),[['ci',true],['dv',false],['pi',false],['ra',false],['sp',false]]);
 assert.equal(e.nota(),'Celular salvado ou sucata não vai para o cd.');
 // Salvado no dv: o POST leva a condição e o dv.
 await e.change(e.cond('Salvado'),true);await e.change(e.arm('.dv'),true);
 e.ir().click();await settle();
 assert.deepEqual(e.calls(`${ROTA}/${ID}/finalizar`,'POST')[0].body,{condicao:'Salvado',armazem:'.dv',campos:{}});
 assert.equal(e.janela(),null);
});

test('18/12 item 1: what is not celular keeps cd and dv in Salvado and Sucata, with no celular note',async()=>{
 const e=await setup();await e.entrar();
 await e.abrir(ID_MALA);
 await e.change(e.cond('Salvado'),true);
 assert.deepEqual(e.armazens().map(([n])=>n),['cd','ci','dv','pi','ra','sp']);
 assert.equal(e.nota(),null);
});

test('18/12 item 2: Thatcher (the Manutenção line with Editar in the group) sees Finalizar and the editable cells in consulta; the preview, the POST and the PATCH leave the screen; the Financeiro, the pick box and the Excel stay off',async()=>{
 const e=await setup({me:THATCHER});await e.entrar();
 const sec=e.d.querySelector('[data-pv-manutencao]');
 assert.ok(sec&&sec.classList.contains('pv-consulta'),'modo consulta');
 assert.ok(e.botao(ID),'o botão Finalizar aparece');
 assert.equal(e.botao(ID).textContent,'Finalizar');
 assert.ok(sec.querySelector(`[data-pm-abrir][data-pm-id="${ID}"]`),'Técnico e Serviço abrem');
 assert.equal(sec.querySelector('[data-pm-pick]'),null);assert.equal(sec.querySelector('[data-pm-excel]'),null);
 assert.equal(sec.querySelector('[data-pm-financeiro]'),null);
 await e.abrir(ID);
 assert.ok(e.janela(),'a janela abre');
 assert.equal(e.calls(`${ROTA}/${ID}/finalizar`,'GET').length,1);
 await e.change(e.cond('Salvado'),true);await e.change(e.arm('.dv'),true);
 e.ir().click();await settle();
 assert.equal(e.calls(`${ROTA}/${ID}/finalizar`,'POST').length,1);
 assert.equal(e.janela(),null);
 // O PATCH (Técnico, Serviço, Valor) também sai; o Financeiro e as rotas que não são dela, não.
 assert.equal(await e.m.pedir(`${ROTA}/${ID}`,{method:'PATCH',headers:{'Content-Type':'application/json'},body:JSON.stringify({tecnico:null})}),200);
 for(const [u,o] of [[`${ROTA}/financeiro/previa`,{method:'POST',body:'{}'}],[`${ROTA}/${ID}`,{method:'DELETE'}],[`${ROTA}/${ID}/finalizar`,{method:'PATCH',body:'{}'}],[`${ROTA}/m1/finalizar`],['/api/erp-local/state']])
  assert.equal(await e.m.pedir(u,o),'Fora do acesso desta tela.',`${o?.method||'GET'} ${u}`);
});

test('18/12 item 2: with Ver only (no Editar) the list stays read-only: no Finalizar, no menu, and the preview, the POST and the PATCH are barred; the server saying pode_editar without the /me box does not open the button either',async()=>{
 for(const podeEditar of [false,true]){
  const e=await setup({me:SO_VER,podeEditar});await e.entrar();
  const sec=e.d.querySelector('[data-pv-manutencao]');
  assert.ok(sec,'a lista abre');
  assert.equal(e.botao(ID),null,`podeEditar=${podeEditar}`);
  assert.equal(sec.querySelector('[data-pm-abrir]'),null);
  for(const [u,o] of [[`${ROTA}/${ID}/finalizar`],[`${ROTA}/${ID}/finalizar`,{method:'POST',body:'{}'}],[`${ROTA}/${ID}`,{method:'PATCH',body:'{}'}]])
   assert.equal(await e.m.pedir(u,o),'Fora do acesso desta tela.',u);
  assert.equal(e.calls(`${ROTA}/${ID}/finalizar`).length,0);
 }
});
