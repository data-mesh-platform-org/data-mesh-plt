-- =============================================================================
-- One role per domain: a person can be an Owner in one domain and a Steward or a
-- plain Member in another. Until here the platform role decided, and it followed
-- the person into every domain of theirs.
-- iam.users.role and catalog.domains.owner_id stay as they are, so the previous
-- version of the code still finds them.
-- Atlas manages the transaction; do NOT add explicit BEGIN/COMMIT here.
-- =============================================================================

ALTER TABLE catalog.domain_members DROP CONSTRAINT chk_domain_member_role;

-- What each member could do in the domain, as a role in it.
UPDATE catalog.domain_members m
SET role = CASE
    WHEN d.owner_id = m.user_id THEN 'owner'
    WHEN u.role = 'DATA_OWNER' THEN 'owner'
    WHEN u.role = 'DATA_STEWARD' THEN 'steward'
    ELSE 'member'
END
FROM catalog.domains d, iam.users u
WHERE d.id = m.domain_id
  AND u.id = m.user_id;

-- A registered owner who was not a member becomes one, as the domain's Owner.
INSERT INTO catalog.domain_members (domain_id, user_id, role)
SELECT id, owner_id, 'owner'
FROM catalog.domains
WHERE owner_id IS NOT NULL
ON CONFLICT (domain_id, user_id) DO NOTHING;

ALTER TABLE catalog.domain_members
    ADD CONSTRAINT chk_domain_member_role CHECK (role IN ('owner', 'steward', 'member'));

-- =============================================================================
-- ROLLBACK (run manually if needed):
-- ALTER TABLE catalog.domain_members DROP CONSTRAINT chk_domain_member_role;
-- UPDATE catalog.domain_members SET role = 'maintainer' WHERE role IN ('owner', 'steward');
-- ALTER TABLE catalog.domain_members
--     ADD CONSTRAINT chk_domain_member_role CHECK (role IN ('maintainer', 'member'));
-- =============================================================================
