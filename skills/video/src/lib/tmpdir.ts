// Session-scoped temporary directory under /tmp/claude-video/<uuid>/.
// Each session gets a unique subdir; cleanup removes ONLY that subdir.

import { randomUUID } from 'node:crypto';
import * as fs from 'node:fs/promises';
import * as path from 'node:path';

const PARENT_DIR = '/tmp/claude-video';
const SIGINT_MARK = Symbol.for('claude-video.tmpdir.sigintHandler');

export interface SessionTmpdir {
  readonly path: string;
  cleanup(): Promise<void>;
}

type MarkedHandler = NodeJS.SignalsListener & { [SIGINT_MARK]?: true };

function registerSignalHandlers(dir: string): void {
  const handler: MarkedHandler = () => {
    try {
      // Best-effort sync cleanup on signal.
      // eslint-disable-next-line @typescript-eslint/no-require-imports
      const fsSync = require('node:fs') as typeof import('node:fs');
      fsSync.rmSync(dir, { recursive: true, force: true });
    } catch {
      // ignore
    }
  };
  handler[SIGINT_MARK] = true;
  process.on('SIGINT', handler);
  process.on('SIGTERM', handler);
  process.on('exit', handler);
}

/**
 * Create a unique temporary directory under `/tmp/claude-video/<uuid>/`.
 * Registers a SIGINT/SIGTERM/exit handler for best-effort cleanup
 * (skipped when `opts.keep` is true).
 */
export async function createSessionTmpdir(
  opts: { keep?: boolean } = {},
): Promise<SessionTmpdir> {
  await fs.mkdir(PARENT_DIR, { recursive: true, mode: 0o700 });
  const id = randomUUID();
  const dir = path.join(PARENT_DIR, id);
  await fs.mkdir(dir, { recursive: true });

  // keep: the caller returns files from this dir to its own caller, so do not
  // delete it on process exit/signal. Explicit cleanup() still works.
  if (!opts.keep) registerSignalHandlers(dir);

  return {
    path: dir,
    async cleanup() {
      // Remove ONLY this session's subdir. Never touch parent or siblings.
      await fs.rm(dir, { recursive: true, force: true });
    },
  };
}

/**
 * Test-only helper: returns the number of SIGINT listeners registered by
 * this module on `process`.
 */
export function __getRegisteredSigintHandlerCount(): number {
  const listeners = process.listeners('SIGINT') as MarkedHandler[];
  return listeners.filter((l) => l && l[SIGINT_MARK] === true).length;
}
