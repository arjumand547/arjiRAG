-- Run in Supabase SQL Editor. API access uses the backend service key and repeats
-- ownership checks; RLS also protects direct browser access with the anon key.
create extension if not exists pgcrypto;

create table if not exists public.profiles (
  id uuid primary key references auth.users(id) on delete cascade,
  email text,
  display_name text,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);
create table if not exists public.knowledge_bases (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null references auth.users(id) on delete cascade,
  name text not null,
  description text not null default '',
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);
create index if not exists knowledge_bases_user_idx on public.knowledge_bases(user_id);
create table if not exists public.documents (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null references auth.users(id) on delete cascade,
  knowledge_base_id uuid not null references public.knowledge_bases(id) on delete cascade,
  name text not null,
  size_bytes bigint not null default 0,
  content_hash text not null,
  source_type text not null default 'file' check (source_type in ('file','text')),
  status text not null default 'processing' check (status in ('processing','ready','failed')),
  chunk_count integer not null default 0,
  error_message text,
  created_at timestamptz not null default now(),
  unique(user_id, knowledge_base_id, content_hash)
);
create index if not exists documents_owner_idx on public.documents(user_id, knowledge_base_id, created_at desc);
create table if not exists public.assistants (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null references auth.users(id) on delete cascade,
  knowledge_base_id uuid not null references public.knowledge_bases(id) on delete cascade,
  name text not null default 'Knowledge Assistant',
  description text not null default '',
  welcome_message text not null default 'Ask me anything about the knowledge base.',
  instructions text not null default '',
  language text not null default 'English',
  style text not null default 'Clear and concise',
  show_citations boolean not null default true,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  unique(user_id, knowledge_base_id)
);
create table if not exists public.share_links (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null references auth.users(id) on delete cascade,
  knowledge_base_id uuid not null references public.knowledge_bases(id) on delete cascade,
  token text not null unique,
  enabled boolean not null default true,
  created_at timestamptz not null default now(),
  unique(user_id, knowledge_base_id)
);
create index if not exists share_links_enabled_idx on public.share_links(token) where enabled;
create table if not exists public.conversations (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null references auth.users(id) on delete cascade,
  knowledge_base_id uuid not null references public.knowledge_bases(id) on delete cascade,
  title text not null default 'New conversation',
  is_public boolean not null default false,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);
create index if not exists conversations_owner_idx on public.conversations(user_id, created_at desc);
create table if not exists public.messages (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null references auth.users(id) on delete cascade,
  conversation_id uuid not null references public.conversations(id) on delete cascade,
  role text not null check (role in ('user','assistant')),
  content text not null,
  citations jsonb not null default '[]'::jsonb,
  created_at timestamptz not null default now()
);
create index if not exists messages_conversation_idx on public.messages(user_id, conversation_id, created_at);

create or replace function public.handle_new_user() returns trigger language plpgsql security definer set search_path = '' as $$
begin
  insert into public.profiles(id, email, display_name)
  values (new.id, new.email, coalesce(new.raw_user_meta_data->>'display_name',''))
  on conflict (id) do update set email = excluded.email;
  return new;
end; $$;
drop trigger if exists on_auth_user_created on auth.users;
create trigger on_auth_user_created after insert on auth.users for each row execute procedure public.handle_new_user();

alter table public.profiles enable row level security;
alter table public.knowledge_bases enable row level security;
alter table public.documents enable row level security;
alter table public.assistants enable row level security;
alter table public.share_links enable row level security;
alter table public.conversations enable row level security;
alter table public.messages enable row level security;

create policy "profiles own read" on public.profiles for select to authenticated using (id = auth.uid());
create policy "profiles own update" on public.profiles for update to authenticated using (id = auth.uid()) with check (id = auth.uid());
create policy "knowledge bases own access" on public.knowledge_bases for all to authenticated using (user_id = auth.uid()) with check (user_id = auth.uid());
create policy "documents own access" on public.documents for all to authenticated using (user_id = auth.uid()) with check (user_id = auth.uid());
create policy "assistants own access" on public.assistants for all to authenticated using (user_id = auth.uid()) with check (user_id = auth.uid());
create policy "share links own access" on public.share_links for all to authenticated using (user_id = auth.uid()) with check (user_id = auth.uid());
create policy "conversations own access" on public.conversations for all to authenticated using (user_id = auth.uid()) with check (user_id = auth.uid());
create policy "messages own access" on public.messages for all to authenticated using (user_id = auth.uid()) with check (user_id = auth.uid());

grant select, update on public.profiles to authenticated;
grant all on public.knowledge_bases, public.documents, public.assistants, public.share_links, public.conversations, public.messages to authenticated;
grant usage on schema public to service_role;
grant all on public.profiles, public.knowledge_bases, public.documents, public.assistants, public.share_links, public.conversations, public.messages to service_role;
