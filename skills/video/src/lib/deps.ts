// Dependency checks for external binaries on PATH.

import * as fs from 'node:fs';
import * as path from 'node:path';

// Mapping of known binaries → install hint. Unknown binaries get a generic hint.
const INSTALL_HINTS: Record<string, string> = {
  ffmpeg: 'brew install ffmpeg',
  ffprobe: 'brew install ffmpeg',
  'whisper-cli': 'brew install whisper-cpp  # provides whisper-cli binary',
  'yt-dlp': 'brew install yt-dlp',
  rclone: 'brew install rclone  # configure with `rclone config`',
  aws: 'brew install awscli  # configure with `aws configure`',
};

function isExecutable(file: string): boolean {
  try {
    fs.accessSync(file, fs.constants.X_OK);
    const stat = fs.statSync(file);
    return stat.isFile();
  } catch {
    return false;
  }
}

function findOnPath(binary: string): string | null {
  const PATH = process.env.PATH ?? '';
  const sep = process.platform === 'win32' ? ';' : ':';
  for (const dir of PATH.split(sep)) {
    if (!dir) continue;
    const full = path.join(dir, binary);
    if (isExecutable(full)) return full;
  }
  return null;
}

/**
 * Resolve a binary name to its absolute path on PATH.
 * Returns null if not found.
 */
export function resolveBinary(binary: string): string | null {
  return findOnPath(binary);
}

/**
 * Verify that all given binaries are available on PATH.
 * Throws with install hint + missing binary name if any are missing.
 * Returns a map of binary name → absolute path for all resolved binaries.
 */
export async function ensureDeps(
  binaries: ReadonlyArray<string>,
): Promise<Record<string, string>> {
  const missing: string[] = [];
  const resolved: Record<string, string> = {};
  for (const bin of binaries) {
    const fullPath = findOnPath(bin);
    if (fullPath) {
      resolved[bin] = fullPath;
    } else {
      missing.push(bin);
    }
  }
  if (missing.length === 0) return resolved;

  const hints = missing
    .map((b) => `  - ${b}: ${INSTALL_HINTS[b] ?? `install ${b} (e.g. \`brew install ${b}\`)`}`)
    .join('\n');
  throw new Error(
    `Missing required binaries: ${missing.join(', ')}\nInstall hint:\n${hints}`,
  );
}
