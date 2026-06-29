-- Optional day-one seed. Drop a handful of topics so the first cron tick has
-- something to write about; otherwise Grok picks trending topics itself.
insert into topics (text) values
  ('airport security theater'),
  ('group chats that never die'),
  ('self-checkout machines'),
  ('AI writing your performance review'),
  ('the gym in January'),
  ('subscription fatigue'),
  ('open-plan offices'),
  ('dating app small talk')
on conflict (text) do nothing;
