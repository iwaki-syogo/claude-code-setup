// Destination validation utilities for upload targets.

export interface ParsedDestination {
  tool: 'aws' | 'rclone';
  bucket?: string;
  key?: string;
  remote?: string;
  path?: string;
  raw: string;
}

// [S4] Shared rclone pattern regex (excludes known non-rclone schemes).
const RCLONE_RE = /^[a-zA-Z][a-zA-Z0-9_-]*:/;
const NON_RCLONE_PREFIXES = ['ftp:', 'gs:', 'http:', 'https:'];

function isRclonePattern(dest: string): boolean {
  return RCLONE_RE.test(dest) && !NON_RCLONE_PREFIXES.some((p) => dest.startsWith(p));
}

/** Determine which CLI tool to use for a given destination string. */
export function resolveToolForDestination(dest: string): 'aws' | 'rclone' {
  if (dest.startsWith('s3://')) return 'aws';
  if (isRclonePattern(dest)) return 'rclone';
  throw new Error(`Unsupported destination: ${dest}`);
}

/** Parse a destination string into its components. */
export function parseDestination(dest: string): ParsedDestination {
  if (!dest) {
    throw new Error('Destination cannot be empty');
  }

  // s3://bucket/key
  if (dest.startsWith('s3://')) {
    const withoutScheme = dest.slice(5); // remove 's3://'
    const slashIdx = withoutScheme.indexOf('/');
    if (slashIdx === -1) {
      return { tool: 'aws', bucket: withoutScheme, key: '', raw: dest };
    }
    const bucket = withoutScheme.slice(0, slashIdx);
    const key = withoutScheme.slice(slashIdx + 1);
    return { tool: 'aws', bucket, key, raw: dest };
  }

  // rclone pattern: remote:path
  if (isRclonePattern(dest)) {
    const colonIdx = dest.indexOf(':');
    const remote = dest.slice(0, colonIdx);
    const remotePath = dest.slice(colonIdx + 1);

    // [SEC-S3] Reject path traversal in rclone paths
    if (remotePath.split('/').includes('..')) {
      throw new Error('rclone path contains `..` traversal segment');
    }

    return { tool: 'rclone', remote, path: remotePath, raw: dest };
  }

  throw new Error(`Unsupported destination format: ${dest}`);
}
