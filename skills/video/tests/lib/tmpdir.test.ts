import { describe, it, expect } from 'vitest';
import * as fs from 'node:fs/promises';
import * as path from 'node:path';
import {
  createSessionTmpdir,
  __getRegisteredSigintHandlerCount,
} from '../../src/lib/tmpdir';

const UUID_RE =
  /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

describe('createSessionTmpdir', () => {
  it('creates a directory under /tmp/claude-video/<uuid>/', async () => {
    const tmp = await createSessionTmpdir();
    try {
      expect(tmp.path.startsWith('/tmp/claude-video/')).toBe(true);
      const leaf = path.basename(tmp.path.replace(/\/$/, ''));
      expect(leaf).toMatch(UUID_RE);
      const stat = await fs.stat(tmp.path);
      expect(stat.isDirectory()).toBe(true);
    } finally {
      await tmp.cleanup();
    }
  });

  it('generates unique (non-colliding) UUIDs across calls', async () => {
    const a = await createSessionTmpdir();
    const b = await createSessionTmpdir();
    try {
      expect(a.path).not.toBe(b.path);
    } finally {
      await a.cleanup();
      await b.cleanup();
    }
  });

  it('cleanup() removes only its own subdir, not the parent /tmp/claude-video', async () => {
    const tmp = await createSessionTmpdir();
    const parent = '/tmp/claude-video';
    // Create a sibling to prove the parent is untouched.
    const sibling = path.join(parent, 'sentinel-do-not-delete');
    await fs.mkdir(sibling, { recursive: true });
    try {
      await tmp.cleanup();
      await expect(fs.stat(tmp.path)).rejects.toMatchObject({ code: 'ENOENT' });
      const parentStat = await fs.stat(parent);
      expect(parentStat.isDirectory()).toBe(true);
      const siblingStat = await fs.stat(sibling);
      expect(siblingStat.isDirectory()).toBe(true);
    } finally {
      await fs.rm(sibling, { recursive: true, force: true });
    }
  });

  it('registers a SIGINT handler when a session tmpdir is created', async () => {
    const before = __getRegisteredSigintHandlerCount();
    const tmp = await createSessionTmpdir();
    try {
      const after = __getRegisteredSigintHandlerCount();
      expect(after).toBeGreaterThan(before);
    } finally {
      await tmp.cleanup();
    }
  });
});
