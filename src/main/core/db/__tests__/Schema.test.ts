import { describe, expect, it } from 'vitest'
import { PROXIES_SCHEMA, generateCreateTableSQL } from '../Schema'

describe('PROXIES_SCHEMA (CR-006)', () => {
  it('does not declare a groupId foreign key, so fresh installs match upgraded databases', () => {
    // SQLiteDB.syncAllTableSchemas only runs ALTER TABLE ADD COLUMN for existing databases,
    // which cannot add a foreign key. Declaring one here would only apply to brand-new
    // installs (via CREATE TABLE), leaving upgraded databases without the constraint.
    // groupId validity is enforced in the application layer instead
    // (ProxyManager.resolveProxyGroupId), so no DB-level foreign key is needed.
    expect(PROXIES_SCHEMA.foreignKeys ?? []).toEqual([])
    expect(generateCreateTableSQL(PROXIES_SCHEMA)).not.toMatch(/FOREIGN KEY/i)
  })
})
