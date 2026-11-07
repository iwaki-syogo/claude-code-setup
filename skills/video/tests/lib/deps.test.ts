import { describe, it, expect } from 'vitest';
import { ensureDeps } from '../../src/lib/deps';

describe('ensureDeps', () => {
  it('resolves when all binaries are on PATH (sh is always present)', async () => {
    const result = await ensureDeps(['sh']);
    expect(result).toBeDefined();
    expect(typeof result.sh).toBe('string');
    expect(result.sh).toMatch(/\/sh$/);
  });

  it('throws with an install hint when a binary is missing', async () => {
    const bogus = 'definitely-not-a-real-binary-xyz-123';
    await expect(ensureDeps([bogus])).rejects.toThrow(
      /install|brew|apt|choco/i,
    );
  });

  it('error message references the missing binary name', async () => {
    const bogus = 'another-bogus-binary-abc';
    await expect(ensureDeps([bogus])).rejects.toThrow(new RegExp(bogus));
  });
});
