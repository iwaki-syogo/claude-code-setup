// Disk free-space helpers. Uses fs.statfs when available, falls back to `df`.

import * as fs from 'node:fs/promises';
import { exec } from './exec.js';

/**
 * Returns the number of free bytes available at the filesystem containing `path`.
 */
export async function getFreeSpace(p: string): Promise<number> {
  // Node 18.15+: fs.statfs
  const statfs = (fs as unknown as { statfs?: (p: string) => Promise<{ bavail: bigint | number; bsize: bigint | number }> }).statfs;
  if (typeof statfs === 'function') {
    const s = await statfs(p);
    const bavail = typeof s.bavail === 'bigint' ? Number(s.bavail) : s.bavail;
    const bsize = typeof s.bsize === 'bigint' ? Number(s.bsize) : s.bsize;
    return bavail * bsize;
  }
  // Fallback: `df -k <path>` → KiB available in 4th column of data row.
  const { stdout } = await exec('df', ['-k', p]);
  const lines = stdout.trim().split('\n');
  const dataLine = lines[lines.length - 1];
  const cols = dataLine.trim().split(/\s+/);
  const availKiB = Number(cols[3]);
  if (!Number.isFinite(availKiB)) {
    throw new Error(`getFreeSpace: failed to parse df output: ${stdout}`);
  }
  return availKiB * 1024;
}

/**
 * Throws if the free space at `path` is less than `requiredBytes`.
 */
export async function ensureFreeSpace(
  p: string,
  requiredBytes: number,
): Promise<void> {
  const free = await getFreeSpace(p);
  if (free < requiredBytes) {
    throw new Error(
      `ensureFreeSpace: insufficient free space at ${p}: need ${requiredBytes} bytes, have ${free} bytes`,
    );
  }
}
