// `concat` command: concatenate multiple video files using ffmpeg.
//
// Flow:
//   1. Validate input via concatInputSchema.
//   2. Check all input files exist on disk.
//   3. Ensure ffmpeg/ffprobe are available.
//   4. Probe each file for video/audio properties and duration.
//   5. If all files share the same resolution/fps/sample_rate, use the fast
//      concat demuxer (stream copy). Otherwise, normalize via filter_complex
//      to match the first file's properties.
//   6. Return the output path and total duration.

import * as fs from 'node:fs';
import { writeFile } from 'node:fs/promises';
import * as path from 'node:path';

import { exec } from '../lib/exec.js';
import { createSessionTmpdir } from '../lib/tmpdir.js';
import { ensureDeps } from '../lib/deps.js';
import { concatInputSchema } from '../schemas/index.js';

export interface ConcatResult {
  status: 'ok';
  output_path: string;
  duration_sec: number;
  warnings: string[];
}

interface ProbeInfo {
  width: number;
  height: number;
  r_frame_rate: string;
  sample_rate: string;
  duration: number;
}

interface FfprobeStream {
  codec_type?: string;
  width?: number;
  height?: number;
  r_frame_rate?: string;
  sample_rate?: string;
}

interface FfprobeOutput {
  streams?: FfprobeStream[];
  format?: { duration?: string };
}

/** Parse rational frame rate like "30/1" to a number. */
function parseFps(rate: string): number {
  const parts = rate.split('/');
  if (parts.length === 2) {
    const num = Number(parts[0]);
    const den = Number(parts[1]);
    if (den !== 0) return num / den;
  }
  return Number(rate);
}

/** Probe a single file for video/audio properties and duration. */
async function probeFile(
  bins: Record<string, string>,
  filePath: string,
): Promise<ProbeInfo> {
  const { stdout } = await exec(bins['ffprobe'], [
    '-v',
    'error',
    '-show_entries',
    'stream=width,height,r_frame_rate,sample_rate,codec_type',
    '-show_entries',
    'format=duration',
    '-of',
    'json',
    filePath,
  ]);

  const json = JSON.parse(stdout) as FfprobeOutput;
  const streams = json.streams ?? [];
  const videoStream = streams.find((s) => s.codec_type === 'video');
  const audioStream = streams.find((s) => s.codec_type === 'audio');

  const rawDuration = Number(json.format?.duration);
  const duration = Number.isFinite(rawDuration) ? rawDuration : 0;

  return {
    width: videoStream?.width ?? 0,
    height: videoStream?.height ?? 0,
    r_frame_rate: videoStream?.r_frame_rate ?? '30/1',
    sample_rate: audioStream?.sample_rate ?? '48000',
    duration,
  };
}

/** Check if all probed files have matching video/audio properties. */
function allMatch(probes: ProbeInfo[]): boolean {
  if (probes.length <= 1) return true;
  const ref = probes[0];
  return probes.every(
    (p) =>
      p.width === ref.width &&
      p.height === ref.height &&
      p.r_frame_rate === ref.r_frame_rate &&
      p.sample_rate === ref.sample_rate,
  );
}

export async function handleConcat(input: unknown): Promise<ConcatResult> {
  const parsed = concatInputSchema.parse(input);
  const { files, force } = parsed;

  // 1. Check all input files exist.
  for (const f of files) {
    if (!fs.existsSync(f)) {
      throw new Error(`file not found: ${f}`);
    }
  }

  // 2. Resolve output path.
  const output = parsed.output ?? `./out_concat_${Date.now()}.mp4`;

  // 3. Check output does not already exist (unless force).
  if (fs.existsSync(output) && !force) {
    throw new Error(
      `output file already exists: ${output}. Use force=true to overwrite.`,
    );
  }

  // 4. Ensure dependencies.
  const bins = await ensureDeps(['ffmpeg', 'ffprobe']);

  // 5. Probe each file.
  const probes: ProbeInfo[] = [];
  for (const f of files) {
    probes.push(await probeFile(bins, f));
  }

  const totalDuration = probes.reduce((sum, p) => sum + p.duration, 0);
  const warnings: string[] = [];

  // 6. Build and run ffmpeg command.
  if (allMatch(probes)) {
    // Fast path: concat demuxer with stream copy.
    const session = await createSessionTmpdir();
    try {
      const filelistPath = path.join(session.path, 'filelist.txt');
      const filelistContent = files
        .map((f) => `file '${f.replace(/'/g, "'\\''")}'`)
        .join('\n');
      await writeFile(filelistPath, filelistContent, 'utf-8');

      const ffmpegArgs = ['-nostdin'];
      if (force) ffmpegArgs.push('-y');
      ffmpegArgs.push(
        '-f', 'concat',
        '-safe', '0',
        '-i', filelistPath,
        '-c', 'copy',
        output,
      );

      await exec(bins['ffmpeg'], ffmpegArgs);
    } finally {
      try { await session.cleanup(); } catch { /* best-effort */ }
    }
  } else {
    // Slow path: normalize via filter_complex to first file's properties.
    const ref = probes[0];
    const fps = parseFps(ref.r_frame_rate);
    const sr = ref.sample_rate;

    warnings.push(
      `files have different properties; re-encoding to ${ref.width}x${ref.height} ${fps}fps ${sr}Hz`,
    );

    // Build input args: -i file1 -i file2 ...
    const inputArgs: string[] = [];
    for (const f of files) {
      inputArgs.push('-i', f);
    }

    // Build filter_complex string.
    const filterParts: string[] = [];
    const concatInputLabels: string[] = [];

    for (let i = 0; i < files.length; i++) {
      const vLabel = `v${i}`;
      const aLabel = `a${i}`;
      filterParts.push(
        `[${i}:v]scale=${ref.width}:${ref.height},fps=${fps}[${vLabel}]`,
      );
      filterParts.push(
        `[${i}:a]aresample=${sr}[${aLabel}]`,
      );
      concatInputLabels.push(`[${vLabel}][${aLabel}]`);
    }

    filterParts.push(
      `${concatInputLabels.join('')}concat=n=${files.length}:v=1:a=1[outv][outa]`,
    );

    const filterComplex = filterParts.join(';');

    const ffmpegArgs = ['-nostdin'];
    if (force) ffmpegArgs.push('-y');
    ffmpegArgs.push(
      ...inputArgs,
      '-filter_complex', filterComplex,
      '-map', '[outv]',
      '-map', '[outa]',
      output,
    );

    await exec(bins['ffmpeg'], ffmpegArgs);
  }

  return {
    status: 'ok',
    output_path: output,
    duration_sec: totalDuration,
    warnings,
  };
}
