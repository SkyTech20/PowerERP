"""The quote acceptance links feature (docs/decisions/0041 §4.5, §12 and the wave 7 notes of §15): `sales.quote_links`
(module 09, code 09A, released, lowest tier TEAM) opens the per-recipient acceptance links of a sent quote, apart
from `sales.portal` (module 11, the customer portal, still unreleased).

The registry seed (powererp/seed/registry.py) inserts the feature when it is missing but never touches a published
plan version that already has v2 features (0040 §3: a change is a new version made by the operator). A database
seeded before this feature existed would therefore never open links on any plan. This data migration:

- registers the feature in catalog_features when the registry has module 09 (a fresh database has no module yet:
  the seed adds both at start-up);
- adds it to every plan version (any status: a subscription pinned to a retired version keeps working) of a tier
  plan of rank TEAM (1) to INDUSTRY (3) that already grants `sales.quotes`; Enterprise (4) is left out, like the
  seed (its entitlements are the operator's, who adds the feature);
- adds it to the `features` snapshot of the subscriptions (trials) of those plans whose snapshot grants
  `sales.quotes` (flat {key: value} or nested {"features": {...}} form).

No price, no negotiated row and no other feature is read or written.

It also gives the USER role (everything a plain user could do before roles, as migration 0065 did for the other
actions) the new action `sales.quotes:convert` (0041 §12.2: a rep converts its quotes; the route comes with the
orders, W4).

Downgrade removes the feature from the snapshots, the plan versions and the registry, and the convert action from
the roles.

Revision ID: 0066
Revises: 0065
Create Date: 2026-12-23
"""

from alembic import op

revision = "0066"
down_revision = "0065"
branch_labels = None
depends_on = None

KEY = "sales.quote_links"

UPGRADE = (
    f"""
INSERT INTO catalog_features (key, module_id, code, name_en, name_fr, kind, period, technical_keys, release_status,
                              sort)
SELECT '{KEY}', '09', '09A', 'Quote acceptance links', 'Liens d''acceptation des soumissions', 'access', 'none',
       '["quotes"]'::jsonb, 'released', coalesce((SELECT sort FROM catalog_features WHERE key = 'sales.quotes'), 0)
WHERE EXISTS (SELECT 1 FROM catalog_modules WHERE id = '09')
ON CONFLICT (key) DO NOTHING
""",
    f"""
INSERT INTO plan_features (plan_version_id, feature_key, value)
SELECT v.id, '{KEY}', NULL
FROM plan_versions v
JOIN plans p ON p.id = v.plan_id AND p.kind = 'tier' AND p.tier_rank BETWEEN 1 AND 3
WHERE EXISTS (SELECT 1 FROM catalog_features f WHERE f.key = '{KEY}')
  AND EXISTS (SELECT 1 FROM plan_features q WHERE q.plan_version_id = v.id AND q.feature_key = 'sales.quotes')
ON CONFLICT DO NOTHING
""",
    f"""
UPDATE account_subscriptions s
SET features = s.features || jsonb_build_object('{KEY}', NULL)
FROM plans p
WHERE p.id = s.plan_id AND p.kind = 'tier' AND p.tier_rank BETWEEN 1 AND 3
  AND EXISTS (SELECT 1 FROM catalog_features f WHERE f.key = '{KEY}')
  AND jsonb_typeof(s.features) = 'object' AND s.features ? 'sales.quotes' AND NOT s.features ? '{KEY}'
""",
    f"""
UPDATE account_subscriptions s
SET features = jsonb_set(s.features, '{{features,{KEY}}}', 'null'::jsonb)
FROM plans p
WHERE p.id = s.plan_id AND p.kind = 'tier' AND p.tier_rank BETWEEN 1 AND 3
  AND EXISTS (SELECT 1 FROM catalog_features f WHERE f.key = '{KEY}')
  AND jsonb_typeof(s.features -> 'features') = 'object' AND s.features -> 'features' ? 'sales.quotes'
  AND NOT s.features -> 'features' ? '{KEY}'
""",
)

UPGRADE += (
    "INSERT INTO role_permissions (role_id, permission) SELECT id, 'sales.quotes:convert' FROM roles "
    "WHERE code = 'USER' ON CONFLICT DO NOTHING",
)

DOWNGRADE = (
    "DELETE FROM role_permissions WHERE permission = 'sales.quotes:convert'",
    f"""
UPDATE account_subscriptions SET features = jsonb_set(features, '{{features}}', (features -> 'features') - '{KEY}')
WHERE jsonb_typeof(features -> 'features') = 'object' AND features -> 'features' ? '{KEY}'
""",
    f"UPDATE account_subscriptions SET features = features - '{KEY}' "
    f"WHERE jsonb_typeof(features) = 'object' AND features ? '{KEY}'",
    f"DELETE FROM plan_features WHERE feature_key = '{KEY}'",
    f"DELETE FROM catalog_features WHERE key = '{KEY}'",
)


def upgrade() -> None:
    for sql in UPGRADE:
        op.execute(sql)


def downgrade() -> None:
    for sql in DOWNGRADE:
        op.execute(sql)
