// `upload` subcommand: uploads a local video file to a cloud destination.

import * as fs from 'node:fs';

import { exec } from '../lib/exec.js';
import { ensureDeps } from '../lib/deps.js';
import { uploadInputSchema } from '../schemas/index.js';
import { resolveToolForDestination, parseDestination } from '../lib/destination.js';
import { sanitizeStderr } from '../lib/url.js';

export interface UploadResult {
  status: 'ok';
  destination: string;
  tool: string;
  acl: 'private' | 'public';
  warnings: string[];
}

export async function handleUpload(input: unknown): Promise<UploadResult> {
  const parsed = uploadInputSchema.parse(input);

  if (!fs.existsSync(parsed.path)) {
    throw new Error(`file not found: ${parsed.path}`);
  }

  const tool = resolveToolForDestination(parsed.destination);
  const dest = parseDestination(parsed.destination);

  const bins = await ensureDeps([tool]);

  const warnings: string[] = [];

  // Build tool-specific arguments
  let args: string[];
  if (tool === 'aws') {
    args = ['s3', 'cp', parsed.path, parsed.destination];
    args.push('--acl', parsed.public ? 'public-read' : 'private');
  } else {
    // rclone
    args = ['copy', parsed.path, parsed.destination];
    if (parsed.public) {
      warnings.push('Google Drive does not support ACL via rclone; share manually if public access is needed');
    }
  }

  try {
    await exec(bins[tool], args, { timeoutMs: 600_000 });
  } catch (err) {
    const message = err instanceof Error ? err.message : String(err);
    const sanitized = sanitizeStderr(message);
    throw new Error(sanitized);
  }

  // [N2] Post-upload verification (30s timeout — verification should be fast)
  try {
    if (tool === 'aws') {
      await exec(bins[tool], [
        's3api', 'head-object',
        '--bucket', dest.bucket ?? '',
        '--key', dest.key ?? '',
      ], { timeoutMs: 30_000 });
    } else {
      await exec(bins[tool], ['lsf', parsed.destination], { timeoutMs: 30_000 });
    }
  } catch {
    warnings.push('Post-upload verification failed; the file may still have been uploaded successfully');
  }

  return {
    status: 'ok',
    destination: parsed.destination,
    tool,
    acl: parsed.public ? 'public' : 'private',
    warnings,
  };
}
