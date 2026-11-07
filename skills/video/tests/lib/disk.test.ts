import { describe, it, expect } from 'vitest';
import { getFreeSpace, ensureFreeSpace } from '../../src/lib/disk';

describe('getFreeSpace', () => {
  it('returns a non-negative number of bytes for an existing path', async () => {
    const bytes = await getFreeSpace('/tmp');
    expect(typeof bytes).toBe('number');
    expect(Number.isFinite(bytes)).toBe(true);
    expect(bytes).toBeGreaterThanOrEqual(0);
  });
});

describe('ensureFreeSpace', () => {
  it('resolves when plenty of space is available (1 byte requirement)', async () => {
    await expect(ensureFreeSpace('/tmp', 1)).resolves.toBeUndefined();
  });

  it('throws when the required bytes exceed available free space', async () => {
    // 1 EiB requirement — guaranteed to exceed any real disk.
    const huge = Number.MAX_SAFE_INTEGER;
    await expect(ensureFreeSpace('/tmp', huge)).rejects.toThrow();
  });
});
