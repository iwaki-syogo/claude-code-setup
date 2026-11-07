// Overlay subtitles onto a video file using ffmpeg.
// Supports both hard subs (burn into video) and soft subs (muxed track).

import * as fs from 'node:fs';
import * as path from 'node:path';

import { subtitleInputSchema } from '../schemas/index.js';
import { exec } from '../lib/exec.js';
import { ensureDeps } from '../lib/deps.js';

export interface SubtitleResult {
  status: 'ok';
  output_path: string;
  duration_sec: number;
  warnings: string[];
}

/** Escape special characters for ffmpeg filter graph syntax. */
function escapeFilterPath(p: string): string {
  return p.replace(/([\\':;\[\],=])/g, '\\$1');
}

export async function handleSubtitle(
  input: unknown,
): Promise<SubtitleResult> {
  const parsed = subtitleInputSchema.parse(input);

  // Validate file existence.
  if (!fs.existsSync(parsed.video)) {
    throw new Error(`file not found: ${parsed.video}`);
  }
  if (!fs.existsSync(parsed.srt)) {
    throw new Error(`file not found: ${parsed.srt}`);
  }

  // Determine output path.
  const output = parsed.output ?? `./out_subtitle_${Date.now()}.mp4`;

  // Check output file collision.
  if (fs.existsSync(output) && !parsed.force) {
    throw new Error(
      `output file already exists: ${output} (use force:true to overwrite)`,
    );
  }

  // Ensure required binaries.
  const bins = await ensureDeps(['ffmpeg', 'ffprobe']);

  // Probe video duration.
  const { stdout } = await exec(bins['ffprobe'], [
    '-v',
    'error',
    '-show_entries',
    'format=duration',
    '-of',
    'default=noprint_wrappers=1:nokey=1',
    parsed.video,
  ]);
  const duration_sec = Number.parseFloat(stdout.trim());

  // Build ffmpeg arguments.
  const ffmpegArgs: string[] = ['-nostdin'];
  if (parsed.force) ffmpegArgs.push('-y');

  if (parsed.burn) {
    // Hard subs: burn subtitles into video frames.
    // Escape special characters for ffmpeg filter syntax.
    const srtAbsolute = path.resolve(parsed.srt);
    const escaped = escapeFilterPath(srtAbsolute);
    const vf = `subtitles=${escaped}:force_style='FontName=Noto Sans JP'`;
    ffmpegArgs.push(
      '-i',
      parsed.video,
      '-vf',
      vf,
      output,
    );
  } else {
    // Soft subs: mux SRT as a subtitle track.
    ffmpegArgs.push(
      '-i',
      parsed.video,
      '-i',
      parsed.srt,
      '-c',
      'copy',
      '-c:s',
      'mov_text',
      output,
    );
  }

  await exec(bins['ffmpeg'], ffmpegArgs);

  return {
    status: 'ok',
    output_path: output,
    duration_sec: Number.isFinite(duration_sec) ? duration_sec : 0,
    warnings: [],
  };
}
