-- Apply this if the schema was installed before backend service-role grants
-- were added. The secret key stays on the backend; this does not weaken RLS
-- for browser clients.
grant usage on schema public to service_role;
grant all on public.profiles, public.knowledge_bases, public.documents,
  public.assistants, public.share_links, public.conversations, public.messages
  to service_role;
