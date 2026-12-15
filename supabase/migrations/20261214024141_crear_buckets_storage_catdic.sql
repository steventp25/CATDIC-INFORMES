insert into storage.buckets (id, name, public)
values
  ('campo-imagenes', 'campo-imagenes', false),
  ('gpr-escaneos', 'gpr-escaneos', false),
  ('suite-informes', 'suite-informes', false)
on conflict (id) do nothing;
