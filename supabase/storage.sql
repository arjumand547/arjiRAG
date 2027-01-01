-- Run in Supabase SQL Editor before deploying the updated backend.
-- Safe to rerun: this adds one nullable metadata column and configures a
-- private bucket without deleting or rewriting existing Storage objects.

alter table public.documents
  add column if not exists storage_path text;

create index if not exists documents_storage_path_idx
  on public.documents(storage_path)
  where storage_path is not null;

insert into storage.buckets (id, name, public, file_size_limit, allowed_mime_types)
values (
  'arjirag-documents',
  'arjirag-documents',
  false,
  15728640,
  array[
    'application/pdf',
    'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
    'text/plain'
  ]
)
on conflict (id) do update
set public = false,
    file_size_limit = excluded.file_size_limit,
    allowed_mime_types = excluded.allowed_mime_types;

-- Browser users can only access objects whose exact path is linked to one of
-- their own arjiRAG document rows and knowledge bases. The backend uses the
-- server-only Supabase secret key but repeats these ownership checks in code.
drop policy if exists "arjirag owner can read originals" on storage.objects;
create policy "arjirag owner can read originals"
on storage.objects for select to authenticated
using (
  bucket_id = 'arjirag-documents'
  and split_part(objects.name, '/', 1) = auth.uid()::text
  and array_length(string_to_array(objects.name, '/'), 1) = 3
  and exists (
    select 1
    from public.documents d
    join public.knowledge_bases kb on kb.id = d.knowledge_base_id
    where d.storage_path = objects.name
      and d.id::text = split_part(objects.name, '/', 3)
      and d.knowledge_base_id::text = split_part(objects.name, '/', 2)
      and d.user_id = auth.uid()
      and kb.user_id = auth.uid()
  )
);

drop policy if exists "arjirag owner can upload originals" on storage.objects;
create policy "arjirag owner can upload originals"
on storage.objects for insert to authenticated
with check (
  bucket_id = 'arjirag-documents'
  and split_part(objects.name, '/', 1) = auth.uid()::text
  and array_length(string_to_array(objects.name, '/'), 1) = 3
  and exists (
    select 1
    from public.documents d
    join public.knowledge_bases kb on kb.id = d.knowledge_base_id
    where d.storage_path = objects.name
      and d.id::text = split_part(objects.name, '/', 3)
      and d.knowledge_base_id::text = split_part(objects.name, '/', 2)
      and d.user_id = auth.uid()
      and kb.user_id = auth.uid()
  )
);

drop policy if exists "arjirag owner can update originals" on storage.objects;
create policy "arjirag owner can update originals"
on storage.objects for update to authenticated
using (
  bucket_id = 'arjirag-documents'
  and split_part(objects.name, '/', 1) = auth.uid()::text
  and array_length(string_to_array(objects.name, '/'), 1) = 3
  and exists (
    select 1
    from public.documents d
    join public.knowledge_bases kb on kb.id = d.knowledge_base_id
    where d.storage_path = objects.name
      and d.id::text = split_part(objects.name, '/', 3)
      and d.knowledge_base_id::text = split_part(objects.name, '/', 2)
      and d.user_id = auth.uid()
      and kb.user_id = auth.uid()
  )
)
with check (
  bucket_id = 'arjirag-documents'
  and split_part(objects.name, '/', 1) = auth.uid()::text
  and array_length(string_to_array(objects.name, '/'), 1) = 3
  and exists (
    select 1
    from public.documents d
    join public.knowledge_bases kb on kb.id = d.knowledge_base_id
    where d.storage_path = objects.name
      and d.id::text = split_part(objects.name, '/', 3)
      and d.knowledge_base_id::text = split_part(objects.name, '/', 2)
      and d.user_id = auth.uid()
      and kb.user_id = auth.uid()
  )
);

drop policy if exists "arjirag owner can delete originals" on storage.objects;
create policy "arjirag owner can delete originals"
on storage.objects for delete to authenticated
using (
  bucket_id = 'arjirag-documents'
  and split_part(objects.name, '/', 1) = auth.uid()::text
  and array_length(string_to_array(objects.name, '/'), 1) = 3
  and exists (
    select 1
    from public.documents d
    join public.knowledge_bases kb on kb.id = d.knowledge_base_id
    where d.storage_path = objects.name
      and d.id::text = split_part(objects.name, '/', 3)
      and d.knowledge_base_id::text = split_part(objects.name, '/', 2)
      and d.user_id = auth.uid()
      and kb.user_id = auth.uid()
  )
);
