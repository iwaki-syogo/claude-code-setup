// `speed` command: change video playback speed using ffmpeg filters.
//
// Video: setpts=PTS/<rate>
// Audio: atempo chain (0.5-2.0 per stage) + loudnorm normalization

import * as fs from 'node:fs';

import { exec } from '../lib/exec.js';
import { ensureDeps } from '../lib/deps.js';
import { speedInputSchema } from '../schemas/index.js';

export interface SpeedResult {
  status: 'ok';
  output_path: string;
  duration_sec: number;
  warnings: string[];
}

/** Format a number so that integers get one decimal place (e.g. 2 → "2.0"). */
function fmtVal(n: number): string {
  return Number.isInteger(n) ? n.toFixed(1) : String(n);
}

/** Build atempo filter chain for the given rate. Each atempo must be 0.5-2.0. */
export function buildAtempoChain(rate: number): string {
  const parts: string[] = [];
  let remaining = rate;
  if (rate >= 1.0) {
    while (remaining > 2.0) {
      parts.push('atempo=2.0');
      remaining /= 2.0;
    }
    parts.push(`atempo=${fmtVal(remaining)}`);
  } else {
    while (remaining < 0.5) {
      parts.push('atempo=0.5');
      remaining /= 0.5;
    }
    parts.push(`atempo=${fmtVal(remaining)}`);
  }
  return parts.join(',');
}

interface ProbeStream {
  codec_type: string;
}
interface ProbeFormat {
  duration?: string;
}
interface ProbeData {
  streams?: ProbeStream[];
  format?: ProbeFormat;
}

export async function handleSpeed(input: unknown): Promise<SpeedResult> {
  const parsed = speedInputSchema.parse(input);

  if (!fs.existsSync(parsed.path)) {
    throw new Error(`file not found: ${parsed.path}`);
  }

  // Determine output path.
  const outputPath = parsed.output ?? `./out_speed_${Date.now()}.mp4`;

  // Check output file conflict.
  if (fs.existsSync(outputPath) && !parsed.force) {
    throw new Error(
      `output file already exists: ${outputPath}. Use force=true to overwrite.`,
    );
  }

  const bins = await ensureDeps(['ffmpeg', 'ffprobe']);

  // Probe input: get duration and check for audio stream.
  const { stdout } = await exec(bins['ffprobe'], [
    '-v', 'error',
    '-show_entries', 'format=duration',
    '-show_entries', 'stream=codec_type',
    '-of', 'json',
    parsed.path,
  ]);

  const probeData = JSON.parse(stdout) as ProbeData;
  const hasAudio =
    probeData.streams?.some((s) => s.codec_type === 'audio') ?? false;
  const duration = Number.parseFloat(probeData.format?.duration ?? '0');

  const warnings: string[] = [];
  const rate = parsed.rate;

  // Build ffmpeg arguments.
  const ffmpegArgs: string[] = ['-nostdin'];
  if (parsed.force) ffmpegArgs.push('-y');
  ffmpegArgs.push('-i', parsed.path);

  if (hasAudio) {
    const atempoChain = buildAtempoChain(rate);
    const filterComplex =
      `[0:v]setpts=PTS/${rate}[v];` +
      `[0:a]${atempoChain},loudnorm=I=-16:TP=-1.5:LRA=11[a]`;
    ffmpegArgs.push(
      '-filter_complex', filterComplex,
      '-map', '[v]',
      '-map', '[a]',
    );
  } else {
    ffmpegArgs.push(
      '-vf', `setpts=PTS/${rate}`,
      '-an',
    );
  }

  ffmpegArgs.push(outputPath);

  await exec(bins['ffmpeg'], ffmpegArgs);

  const outputDuration = duration / rate;

  return {
    status: 'ok',
    output_path: outputPath,
    duration_sec: outputDuration,
    warnings,
  };
}
