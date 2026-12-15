-- Volta atrás da troca de guarda: o Gerente de Chamados sai e a IA de Chamado reassume,
-- como estava até 15/12/2026. Só com a ordem do Marco ou do Eduardo. Roteiro: ATIVAR.md.
--   ssh davinci-prod "docker exec -i pg18 psql -U pguser -d davinci -v ON_ERROR_STOP=1 -At -F'|'" < apps/gerente-chamados/voltar.sql
set search_path=davinci;
begin;
do $$
declare ia int; gerente int; guardas int;
begin
  update chamados_cerebros set ligada = false, abre_ml = false, exclusivo = false, updated_at = now()
   where nome = 'Gerente de Chamados' and revoked_at is null;
  get diagnostics gerente = row_count;
  update chamados_cerebros set ligada = true, abre_ml = true, exclusivo = true, updated_at = now()
   where nome = 'IA de Chamado' and revoked_at is null;
  get diagnostics ia = row_count;
  select count(*) into guardas from chamados_cerebros where exclusivo and revoked_at is null;
  if ia <> 1 or gerente <> 1 or guardas <> 1 then
    raise exception 'volta NAO feita: esperava 1 cadastro da IA de Chamado (achei %), 1 do Gerente (achei %) e 1 guarda (ficariam %)',
      ia, gerente, guardas;
  end if;
end $$;
commit;
select nome, 'ligada=' || ligada, 'abre_ml=' || abre_ml, 'guarda=' || exclusivo
  from chamados_cerebros where revoked_at is null order by created_at;
