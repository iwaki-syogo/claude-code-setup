// `fetch` subcommand: downloads a video from a URL (YouTube, S3, etc.).

import * as fs from 'node:fs';

import { exec } from '../lib/exec.js';
import { ensureDeps } from '../lib/deps.js';
import { ensureFreeSpace } from '../lib/disk.js';
import { fetchInputSchema } from '../schemas/index.js';
import {
  resolveToolForUrl,
  normalizeS3Url,
  sanitizeStderr,
} from '../lib/url.js';

export interface FetchResult {
  status: 'ok';
  output_path: string;
  size_bytes: number;
  tool: string;
  warnings: string[];
}

export async function handleFetch(input: unknown): Promise<FetchResult> {
  const parsed = fetchInputSchema.parse(input);

  const tool = resolveToolForUrl(parsed.url);
  const outputPath = parsed.output ?? `./out_fetch_${Date.now()}.mp4`;

  // Overwrite guard
  if (fs.existsSync(outputPath) && !parsed.force) {
    throw new Error(
      `output file already exists: ${outputPath} (use force to overwrite)`,
    );
  }

  // Ensure 2 GB free space
  await ensureFreeSpace('.', 2 * 1024 * 1024 * 1024);

  const bins = await ensureDeps([tool]);

  // Normalize S3 HTTPS URL
  const url = tool === 'aws' ? normalizeS3Url(parsed.url) : parsed.url;

  // Build tool-specific arguments
  let args: string[];
  if (tool === 'yt-dlp') {
    args = [
      '--no-playlist',
      '--merge-output-format', 'mp4',
      '-f', 'bestvideo[ext=mp4]+bestaudio[ext=m4a]/mp4',
      '--socket-timeout', '30',
      '-o', outputPath,
      '--', url,
    ];
  } else {
    // aws s3 cp
    args = ['s3', 'cp', url, outputPath];
  }

  try {
    await exec(bins[tool], args, { timeoutMs: 600_000 });
  } catch (err) {
    // Cleanup incomplete files
    try {
      if (fs.existsSync(outputPath)) fs.unlinkSync(outputPath);
      const partFile = outputPath + '.part';
      if (fs.existsSync(partFile)) fs.unlinkSync(partFile);
    } catch {
      // Ignore cleanup errors
    }

    // Sanitize error message
    const message = err instanceof Error ? err.message : String(err);
    const sanitized = sanitizeStderr(message);
    throw new Error(sanitized);
  }

  const warnings: string[] = [];

  return {
    status: 'ok',
    output_path: outputPath,
    size_bytes: fs.existsSync(outputPath) ? fs.statSync(outputPath).size : 0,
    tool,
    warnings,
  };
}
