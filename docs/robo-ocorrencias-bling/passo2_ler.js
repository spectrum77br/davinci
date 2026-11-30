// Em www.bling.com.br (logado): lê as ocorrências de cada pedido da lista, só consulta.
// Roda solto (não espera terminar): o andamento fica em document.documentElement.dataset.ocLeitor.
const entrada = JSON.parse(window.name || '{}');
if (entrada.oc !== 'pendentes') throw new Error('window.name sem a lista de pendentes');
const fila = entrada.pedidos, lidos = [], falhas = [];
const ler = async id => {
  const body = 'xajax=' + encodeURIComponent('#services\\vendas\\#listarOcorrenciasDaVenda') + '&xajaxr=' + Date.now() + '&xajaxargs[]=' + id;
  const r = await fetch('/services/vendas.server.php?f=listarOcorrenciasDaVenda', {method: 'POST', credentials: 'same-origin', headers: {'Content-Type': 'application/x-www-form-urlencoded; charset=UTF-8'}, body});
  const j = JSON.parse(await r.text());
  if (!Array.isArray(j.ocorrencias) || !j.venda || !/^\d+$/.test(String(j.venda.idSituacao))) throw new Error('formato');
  return j;
};
const marca = () => { document.documentElement.dataset.ocLeitor = JSON.stringify({total: fila.length, lidos: lidos.length, falhas: falhas.length, fim: lidos.length + falhas.length === fila.length}); };
(async () => {
  for (const p of fila) {
    try {
      const j = await ler(p.bling_id);
      lidos.push({numero: p.numero, bling_id: p.bling_id, situacao_atual: String(j.venda.idSituacao), ocorrencias: j.ocorrencias.map(o => ({id: String(o.id), data: o.data, hora: o.hora, ocorrencia: o.ocorrencia, usuario: o.usuario, situacao: {id: String(o.situacao && o.situacao.id), nome: o.situacao && o.situacao.nome}}))});
    } catch (e) { falhas.push(p.numero); }
    if ((lidos.length + falhas.length) % 20 === 0) { marca(); window.name = JSON.stringify({oc: 'lidos', pedidos: lidos, falhas}); }
    await new Promise(r => setTimeout(r, 250));
  }
  window.name = JSON.stringify({oc: 'lidos', pedidos: lidos, falhas});
  marca();
})();
({iniciado: fila.length});
