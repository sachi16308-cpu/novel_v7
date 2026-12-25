-- Restore seed catalogue stories that an earlier startup cleanup hid.
-- Real user accounts and junk test stories are not touched.
UPDATE books b
LEFT JOIN app_users u ON u.id = b.user_id
SET b.status_text = CASE
        WHEN b.is_completed = 1
            OR LOWER(COALESCE(b.section_name, '')) = 'recently_completed'
        THEN 'Completed'
        ELSE 'Published'
    END
WHERE b.status_text = 'hidden'
  AND (
        b.user_id IS NULL
        OR b.user_id = 0
        OR LOWER(COALESCE(u.email, '')) LIKE 'seed%'
        OR LOWER(COALESCE(u.email, '')) LIKE '%@wingsaga.local'
        OR LOWER(COALESCE(u.email, '')) LIKE '%@wingsaga.test'
        OR LOWER(COALESCE(u.provider, '')) IN ('seed', 'demo')
    );
