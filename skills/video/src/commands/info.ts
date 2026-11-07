// `info` subcommand: runs ffprobe and returns normalized metadata.

import { stat } from 'node:fs/promises';

import { exec } from '../lib/exec.js';
import { ensureDeps } from '../lib/deps.js';
import { infoInputSchema } from '../schemas/index.js';

export interface InfoResult {
  status: 'ok';
  output_path: null;
  duration_sec: number;
  warnings: string[];
  data: unknown;
}

interface FfprobeFormat {
  duration?: string;
}
interface FfprobeOutput {
  format?: FfprobeFormat;
}

export async function handleInfo(input: unknown): Promise<InfoResult> {
  const parsed = infoInputSchema.parse(input);

  try {
    await stat(parsed.path);
  } catch {
    throw new Error(`file not found: ${parsed.path}`);
  }

  const bins = await ensureDeps(['ffprobe']);

  const { stdout } = await exec(bins['ffprobe'], [
    '-v',
    'error',
    '-print_format',
    'json',
    '-show_format',
    '-show_streams',
    parsed.path,
  ]);

  const json = JSON.parse(stdout) as FfprobeOutput;
  const rawDuration = Number(json.format?.duration);
  const duration = Number.isFinite(rawDuration) ? rawDuration : 0;

  return {
    status: 'ok',
    output_path: null,
    duration_sec: duration,
    warnings: [],
    data: json,
  };
}
