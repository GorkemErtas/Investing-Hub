import { webcrypto } from 'node:crypto';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { transactionId } from '../src/lib/transactionId';

afterEach(() => vi.unstubAllGlobals());

describe('transaction identity across demo origins', () => {
  it('uses the browser UUID generator when available', () => {
    const randomUUID = vi.fn(() => 'c120e6b1-d79e-46f9-a962-2fa28237e052');
    vi.stubGlobal('crypto', { randomUUID });
    expect(transactionId()).toBe('c120e6b1-d79e-46f9-a962-2fa28237e052');
    expect(randomUUID).toHaveBeenCalledOnce();
  });

  it('creates distinct valid v4 UUIDs from secure random bytes on HTTP', () => {
    vi.stubGlobal('crypto', { getRandomValues: webcrypto.getRandomValues.bind(webcrypto) });
    const ids = new Set(Array.from({ length: 100 }, () => transactionId()));
    expect(ids.size).toBe(100);
    for (const id of ids)
      expect(id).toMatch(/^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/);
  });
});
