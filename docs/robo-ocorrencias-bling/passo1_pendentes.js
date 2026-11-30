// Em app.hadken.com (logado no DaVinci): a lista do que falta ler vai para window.name.
const r = await fetch('/api/erp-local/bling-ocorrencias/pendentes', {headers: {Accept: 'application/json'}});
const d = await r.json();
window.name = JSON.stringify({oc: 'pendentes', pedidos: d.pedidos});
({status: r.status, total: d.total, na_lista: d.pedidos.length});
