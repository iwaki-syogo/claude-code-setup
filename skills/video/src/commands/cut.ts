// `cut` subcommand: trims a video file between two timestamps using ffmpeg.

import * as fs from 'node:fs';

import { exec } from '../lib/exec.js';
import { ensureDeps } from '../lib/deps.js';
import { cutInputSchema, parseTimestamp } from '../schemas/index.js';

export interface CutResult {
  status: 'ok';
  output_path: string;
  duration_sec: number;
  warnings: string[];
}

export async function handleCut(input: unknown): Promise<CutResult> {
  const parsed = cutInputSchema.parse(input);

  if (!fs.existsSync(parsed.path)) {
    throw new Error(`file not found: ${parsed.path}`);
  }

  const outputPath = parsed.output ?? `./out_cut_${Date.now()}.mp4`;

  if (fs.existsSync(outputPath) && !parsed.force) {
    throw new Error(
      `output file already exists: ${outputPath} (use force to overwrite)`,
    );
  }

  const bins = await ensureDeps(['ffmpeg']);

  const ffmpegArgs = ['-nostdin'];
  if (parsed.force) ffmpegArgs.push('-y');
  ffmpegArgs.push(
    '-i',
    parsed.path,
    '-ss',
    parsed.from,
    '-to',
    parsed.to,
    '-c',
    'copy',
    '-avoid_negative_ts',
    'make_zero',
    outputPath,
  );

  await exec(bins['ffmpeg'], ffmpegArgs);

  const durationSec = parseTimestamp(parsed.to) - parseTimestamp(parsed.from);

  return {
    status: 'ok',
    output_path: outputPath,
    duration_sec: durationSec,
    warnings: [],
  };
}
