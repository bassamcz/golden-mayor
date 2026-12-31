-- Reconciliation cannot catch a wrong timezone (both sides would move together), so check it on its own.
select current_setting('TimeZone') as timezone
where current_setting('TimeZone') <> 'UTC'
